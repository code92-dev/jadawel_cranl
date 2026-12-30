"""Undoes and redoes the latest tool calls of one MCP endpoint."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import QuerySet

from loguru import logger

from arabase.mcp.protection.policy_state import (
    get_mcp_protection_policy_state,
    verify_policy_snapshot,
)
from arabase.mcp.undo.exceptions import UndoRefusal, UndoRefused
from arabase.mcp.undo.guards import Replay, check_replay, is_undoable
from arabase.mcp.undo.session import (
    mcp_kept_session_id,
    mcp_person_session_id,
    mcp_session_ids,
    mcp_undo_session_id,
)
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.models import Action
from jadawel.core.action.registries import action_type_registry
from jadawel.core.action.signals import ActionCommandType
from jadawel.core.exceptions import LockConflict, PermissionException
from jadawel.core.mcp.errors import SafeMCPToolError
from jadawel.core.mcp.models import MCPEndpoint

_ID_PARAMS = ("application_id", "table_id", "field_id", "view_id")
_NAME_PARAMS = ("application_name", "table_name", "field_name", "view_name")
MAX_DESCRIBED_ROW_IDS = 100


@dataclass
class ReplayResult:
    status: str
    actions: list[Action] = field(default_factory=list)
    refusal: UndoRefusal | None = None


def _get_actions(endpoint: MCPEndpoint, by_person: bool = False) -> QuerySet[Action]:
    """
    What was done through this endpoint, and nothing else: the browser and every
    other endpoint of the user have another session.

    :param by_person: Also what the assistant can't reach any more: the changes its
        ``undo`` skipped and the ones the person undid.
    """

    sessions = (
        mcp_session_ids(endpoint) if by_person else (mcp_undo_session_id(endpoint),)
    )
    return Action.objects.filter(user_id=endpoint.user_id, session__in=sessions)


def _get_done_groups(endpoint: MCPEndpoint, amount: int) -> list[Any]:
    """The groups of the latest calls that aren't undone, newest first."""

    groups = []
    for group in (
        _get_actions(endpoint)
        .filter(undone_at__isnull=True)
        .order_by("-created_on", "-id")
        .values_list("action_group", flat=True)
    ):
        if group not in groups:
            if len(groups) == amount:
                break
            groups.append(group)
    return groups


def _get_actions_to_redo(
    endpoint: MCPEndpoint, by_person: bool = False
) -> QuerySet[Action]:
    """The call that was undone last, unless the endpoint changed something since."""

    actions = _get_actions(endpoint, by_person)
    latest = (
        actions.filter(undone_at__isnull=False)
        .order_by("-undone_at", "-created_on", "-id")
        .first()
    )
    if (
        latest is None
        or actions.filter(
            undone_at__isnull=True, created_on__gt=latest.undone_at
        ).exists()
    ):
        return actions.none()
    return actions.filter(
        action_group=latest.action_group, undone_at=latest.undone_at
    ).order_by("created_on", "id")


def _replay(
    endpoint: MCPEndpoint, policy, actions: list[Action], redo: bool, by_person: bool
) -> None:
    user = endpoint.user
    # Every open tab of the user has to show the result.
    user.web_socket_id = None
    now = datetime.now(tz=timezone.utc)
    for action in actions:
        check_replay(Replay(endpoint, policy, action, redo, by_person))
        action_type = action_type_registry.get(action.type)
        params = action_type.serialized_to_params(action.params)
        if redo:
            action_type.redo(user, params, action)
        else:
            action_type.undo(user, params, action)
        action.error = None
        action.undone_at = None if redo else now
        if by_person and not redo and action.session == mcp_undo_session_id(endpoint):
            action.session = mcp_person_session_id(endpoint)
        elif redo and action.session == mcp_person_session_id(endpoint):
            action.session = mcp_undo_session_id(endpoint)
        action.save()
        action.refresh_from_db(fields=["params"])
    ActionHandler.send_action_done_signal_for_actions(
        user, actions, ActionCommandType.REDO if redo else ActionCommandType.UNDO
    )


def _run(
    endpoint: MCPEndpoint,
    *,
    redo: bool,
    skip: int = 0,
    group: UUID | None = None,
    by_person: bool = False,
) -> ReplayResult:
    """
    Everything one call changed is taken back together, or nothing is: the first
    action that is refused or fails rolls back the others.
    """

    done, nothing = (
        ("redone", "nothing_to_redo") if redo else ("undone", "nothing_to_undo")
    )
    actions: list[Action] = []
    try:
        with transaction.atomic():
            policy = get_mcp_protection_policy_state(endpoint)
            # Keeps the protected fields as they are until the end, and lets only one
            # undo or redo of the endpoint run at a time.
            verify_policy_snapshot(endpoint, policy, lock=True)
            if redo:
                queryset = _get_actions_to_redo(endpoint, by_person)
                if group is not None:
                    queryset = queryset.filter(action_group=group)
            elif group is not None:
                queryset = (
                    _get_actions(endpoint, by_person)
                    .filter(undone_at__isnull=True, action_group=group)
                    .order_by("-created_on", "-id")
                )
            else:
                groups = _get_done_groups(endpoint, skip + 1)
                if len(groups) <= skip:
                    return ReplayResult(nothing)
                own = _get_actions(endpoint).filter(undone_at__isnull=True)
                # What was skipped stays, as far as the assistant is concerned. Left in
                # its session it would be the first one to go at the next undo.
                own.filter(action_group__in=groups[:skip]).update(
                    session=mcp_kept_session_id(endpoint)
                )
                queryset = own.filter(action_group=groups[skip]).order_by(
                    "-created_on", "-id"
                )
            actions = list(queryset.select_for_update(of=("self",)))
            if not actions:
                return ReplayResult(nothing)
            _replay(endpoint, policy, actions, redo, by_person)
    except SafeMCPToolError:
        # The endpoint's protection is unavailable, which blocks every tool.
        raise
    except UndoRefused as exc:
        return ReplayResult("refused", actions, exc.reason)
    except LockConflict:
        return ReplayResult("refused", actions, UndoRefusal.BUSY)
    except PermissionException:
        return ReplayResult("refused", actions, UndoRefusal.NO_PERMISSION)
    except Exception as exc:
        # The exception can carry cell values, so only its type is logged.
        logger.warning(
            "MCP {command} failed with {error}",
            command="redo" if redo else "undo",
            error=type(exc).__name__,
        )
        return ReplayResult("refused", actions, UndoRefusal.FAILED)
    return ReplayResult(done, actions)


def undo_last_change(endpoint: MCPEndpoint, skip: int = 0) -> ReplayResult:
    """
    :param skip: How many of the latest changes to leave in place. Only the person can
        undo those afterwards.
    :raises SafeMCPToolError: When the endpoint's field protection is unavailable.
    """

    return _run(endpoint, redo=False, skip=skip)


def redo_last_change(endpoint: MCPEndpoint) -> ReplayResult:
    """
    :raises SafeMCPToolError: When the endpoint's field protection is unavailable.
    """

    return _run(endpoint, redo=True)


def replay_change_as_person(
    endpoint: MCPEndpoint, group: UUID, *, redo: bool
) -> ReplayResult:
    """
    Undoes one change that the endpoint's owner picked in Jadawel, or redoes the one
    that was undone last. It doesn't have to be the latest: the guards refuse when a
    later change builds on it.

    :raises SafeMCPToolError: When the endpoint's field protection is unavailable.
    """

    return _run(endpoint, redo=redo, group=group, by_person=True)


def describe_action(action: Action, *, with_names: bool = False) -> dict[str, Any]:
    """Which item an action changed. Never what is or was in it."""

    params = action.params
    described = {"change": action.type}
    for key in _ID_PARAMS + (_NAME_PARAMS if with_names else ()):
        if params.get(key) is not None:
            described[key] = params[key]
    if "row_ids" in params:
        described["row_count"] = len(params["row_ids"])
        described["row_ids"] = params["row_ids"][:MAX_DESCRIBED_ROW_IDS]
    if action.type == "mcp_change_without_undo":
        described["tool"] = params["tool"]
    return described


def list_recent_changes(endpoint: MCPEndpoint, limit: int = 20) -> list[dict[str, Any]]:
    """The latest calls that changed something, newest first."""

    redoable = (
        _get_actions_to_redo(endpoint, by_person=True)
        .values_list("action_group", flat=True)
        .first()
    )
    changes: dict[Any, dict[str, Any]] = {}
    # A call has at most a few hundred actions, and old ones are cleaned up.
    for action in (
        _get_actions(endpoint, by_person=True)
        .order_by("-created_on", "-id")
        .iterator(chunk_size=200)
    ):
        key = action.action_group or action.id
        if key not in changes:
            if len(changes) == limit:
                break
            changes[key] = {
                "id": str(key),
                "created_on": action.created_on,
                "undone": action.undone_at is not None,
                "can_undo": action.undone_at is None,
                "can_redo": key == redoable,
                "actions": [],
            }
        change = changes[key]
        change["can_undo"] = change["can_undo"] and is_undoable(action.type)
        change["actions"].insert(0, describe_action(action, with_names=True))
    return list(changes.values())
