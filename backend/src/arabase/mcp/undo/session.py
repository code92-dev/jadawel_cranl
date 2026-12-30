"""Which undo session an MCP call belongs to, and what it left to undo."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from arabase.mcp.undo.exceptions import UNDO_REFUSAL_MESSAGES, UndoRefusal
from jadawel.api.sessions import (
    get_client_undo_redo_action_group_id,
    get_untrusted_client_session_id,
    set_client_undo_redo_action_group_id,
    set_untrusted_client_session_id,
)
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import MCPTool, add_mcp_call_note

# They change data, but aren't a change of their own.
REPLAY_TOOLS = frozenset({"undo", "redo"})


def mcp_undo_session_id(endpoint: MCPEndpoint) -> str:
    """
    The undo session of everything done through one connection.

    It is keyed to the endpoint row and not to the transport, so it is the same for
    every request of a stateless transport, and different for every other connection
    of the same user. The browser uses a random session per tab, so neither side sees
    the other's changes.
    """

    return f"mcp-{endpoint.id}"


def mcp_kept_session_id(endpoint: MCPEndpoint) -> str:
    """Changes that ``undo`` skipped: the assistant leaves them, the person needn't."""

    return f"{mcp_undo_session_id(endpoint)}-kept"


def mcp_person_session_id(endpoint: MCPEndpoint) -> str:
    """Changes that the person undid in Jadawel, which only they may redo."""

    return f"{mcp_undo_session_id(endpoint)}-person"


def mcp_session_ids(endpoint: MCPEndpoint) -> tuple[str, ...]:
    """Every session that holds changes made through the endpoint."""

    return (
        mcp_undo_session_id(endpoint),
        mcp_kept_session_id(endpoint),
        mcp_person_session_id(endpoint),
    )


@contextmanager
def mcp_undo_session(endpoint: MCPEndpoint, action_group: str) -> Iterator[None]:
    """
    Registers the actions of the block under the endpoint's undo session, as one group.
    """

    user = endpoint.user
    previous_session = get_untrusted_client_session_id(user)
    previous_group = get_client_undo_redo_action_group_id(user)
    set_untrusted_client_session_id(user, mcp_undo_session_id(endpoint))
    set_client_undo_redo_action_group_id(user, action_group)
    try:
        yield
    finally:
        set_untrusted_client_session_id(user, previous_session)
        set_client_undo_redo_action_group_id(user, previous_group)


@dataclass
class _Call:
    changed: bool = True
    refusal: UndoRefusal = UndoRefusal.NOT_TRACKED


_current_call: ContextVar[_Call | None] = ContextVar("mcp_undo_call", default=None)


def mark_mcp_call_unchanged() -> None:
    """Tells that the current tool call turned out to have nothing to change."""

    if (call := _current_call.get()) is not None:
        call.changed = False


def mark_mcp_call_changed() -> None:
    """Tells that the current tool call changed something after all."""

    if (call := _current_call.get()) is not None:
        call.changed = True


def mark_mcp_call_not_undoable(reason: UndoRefusal) -> None:
    """Tells why the current tool call registers no undoable action."""

    if (call := _current_call.get()) is not None:
        call.refusal = reason


def run_in_mcp_undo_session(
    endpoint: MCPEndpoint, tool: MCPTool, execute: Callable[[], Any]
) -> Any:
    """
    Runs one tool call so that ``undo`` can take back everything it changed.

    A call that changed something without leaving an undoable action gets a
    placeholder instead. Without it the next ``undo`` would silently take back an
    older change than the one the user means. The tool's answer says so too.
    """

    from arabase.mcp.undo.actions import register_untracked_change
    from arabase.mcp.undo.guards import is_undoable
    from jadawel.core.action.models import Action

    if tool.read_only or tool.type in REPLAY_TOOLS:
        return execute()

    group = str(uuid4())
    call = _Call()
    token = _current_call.set(call)
    try:
        with mcp_undo_session(endpoint, group):
            result = execute()
    finally:
        _current_call.reset(token)

    action_types = list(
        Action.objects.filter(
            user_id=endpoint.user_id,
            session=mcp_undo_session_id(endpoint),
            action_group=group,
        ).values_list("type", flat=True)
    )
    if not action_types and not call.changed:
        return result
    if not action_types:
        register_untracked_change(endpoint, group, tool.type, call.refusal)
    if not action_types or not all(map(is_undoable, action_types)):
        add_mcp_call_note(
            "Note: the `undo` tool can't take this change back. "
            + UNDO_REFUSAL_MESSAGES[call.refusal]
        )
    return result
