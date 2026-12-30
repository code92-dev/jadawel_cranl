import dataclasses
from typing import Any, Optional

from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from arabase.mcp.undo.exceptions import UndoRefusal, UndoRefused
from jadawel.contrib.database.action.scopes import (
    TABLE_ACTION_CONTEXT,
    ViewActionScopeType,
)
from jadawel.core.action.models import Action
from jadawel.core.action.registries import (
    ActionScopeStr,
    ActionTypeDescription,
    UndoableActionType,
    action_type_registry,
)
from jadawel.core.action.scopes import WorkspaceActionScopeType
from jadawel.core.mcp.models import MCPEndpoint


class UntrackedMcpChangeActionType(UndoableActionType):
    """
    Holds the place of an MCP change that can't be undone. Only names the tool and the
    reason, never what was changed.
    """

    type = "mcp_change_without_undo"
    description = ActionTypeDescription(_("Change that can't be undone"))

    @dataclasses.dataclass
    class Params:
        tool: str
        reason: str

    @classmethod
    def do(cls, endpoint: MCPEndpoint, group: str, tool: str, reason: str) -> Action:
        # Created directly, because `register_action` also announces the action to
        # the row history and analytics, and this one says nothing about the data.
        from arabase.mcp.undo.session import mcp_undo_session_id

        return Action.objects.create(
            user_id=endpoint.user_id,
            workspace_id=endpoint.workspace_id,
            type=cls.type,
            params=cls.Params(tool, reason),
            scope=cls.scope(endpoint.workspace_id),
            session=mcp_undo_session_id(endpoint),
            action_group=group,
        )

    @classmethod
    def scope(cls, workspace_id: int) -> ActionScopeStr:
        return WorkspaceActionScopeType.value(workspace_id)

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_being_undone: Action):
        raise UndoRefused(UndoRefusal(params.reason))

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_being_redone: Action):
        raise UndoRefused(UndoRefusal(params.reason))


def register_untracked_change(
    endpoint: MCPEndpoint, group: str, tool: str, reason: UndoRefusal
) -> None:
    UntrackedMcpChangeActionType.do(endpoint, group, tool, reason.value)


class UpdateMcpPageViewActionType(UndoableActionType):
    """
    An HTML page that was published over MCP.

    The page's HTML is kept out of the params, as the artifact boundary wants: they
    point at the page's saved revision and carry a digest of the HTML the change left.
    Undo and redo publish that revision through the same boundary the tools use.
    """

    type = "update_mcp_page_view"
    description = ActionTypeDescription(
        _("Update page"),
        _('Page "%(view_name)s" (%(view_id)s) updated'),
        TABLE_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params:
        endpoint_id: int
        view_id: int
        view_name: str
        table_id: int
        table_name: str
        database_id: int
        database_name: str
        # The digest of the page's HTML and its settings, as they are now.
        html_digest: str
        values: dict[str, Any]
        # What the next undo or redo puts back.
        html_changed: bool
        previous_revision_id: Optional[int]
        previous_values: dict[str, Any]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        endpoint: MCPEndpoint,
        view,
        previous_html: str,
        previous_values: dict[str, Any],
    ) -> None:
        """
        Registers a page change that ``submit_mcp_page_change`` has just published.

        :param view: The page as the change left it.
        :param previous_html: The page's HTML before it.
        :param previous_values: The changed settings with their earlier value.
        """

        from arabase.mcp.protection.artifact_fingerprints import sha256_text

        table = view.table
        cls.register_action(
            user,
            cls.Params(
                endpoint_id=endpoint.id,
                view_id=view.id,
                view_name=view.name,
                table_id=table.id,
                table_name=table.name,
                database_id=table.database_id,
                database_name=table.database.name,
                html_digest=sha256_text(view.html),
                values={key: getattr(view, key) for key in previous_values},
                html_changed=view.html != previous_html,
                previous_revision_id=cls._latest_revision_id(view, previous_html),
                previous_values=previous_values,
            ),
            scope=cls.scope(view.id),
            workspace=table.database.workspace,
        )

    @classmethod
    def scope(cls, view_id: int) -> ActionScopeStr:
        return ViewActionScopeType.value(view_id)

    @staticmethod
    def _latest_revision_id(view, previous_html: str) -> Optional[int]:
        """The revision that keeps the replaced HTML. An empty page has none."""

        if not previous_html or view.html == previous_html:
            return None
        return (
            view.revisions.order_by("-created_on", "-id")
            .values_list("id", flat=True)
            .first()
        )

    @classmethod
    def _swap(cls, user: AbstractUser, params: Params, action: Action) -> None:
        from arabase.mcp.protection.artifact_commands import (
            has_live_page_approval,
            submit_mcp_page_change,
        )
        from arabase.mcp.protection.artifact_fingerprints import sha256_text
        from arabase.views.models import HtmlPageView, HtmlPageViewRevision

        endpoint = MCPEndpoint.objects.filter(
            id=params.endpoint_id, user_id=user.id
        ).first()
        view = (
            HtmlPageView.objects.select_for_update(of=("self",))
            .filter(id=params.view_id)
            .first()
        )
        if endpoint is None or view is None:
            raise UndoRefused(UndoRefusal.MISSING)
        if has_live_page_approval(view):
            raise UndoRefused(UndoRefusal.NEEDS_APPROVAL)
        values = {key: getattr(view, key) for key in params.values}
        if sha256_text(view.html) != params.html_digest or values != params.values:
            raise UndoRefused(UndoRefusal.CHANGED_SINCE)

        current_html = view.html
        html = current_html
        if params.html_changed:
            html = ""
            if params.previous_revision_id is not None:
                revision = HtmlPageViewRevision.objects.filter(
                    id=params.previous_revision_id, html_page_view=view
                ).first()
                # Only the newest revisions are kept.
                if revision is None:
                    raise UndoRefused(UndoRefusal.MISSING)
                html = revision.html

        submit_mcp_page_change(
            user=user,
            endpoint=endpoint,
            view=view,
            html=html,
            protected_field_ids=[],
            pending_view_values=params.previous_values,
            restoring=True,
        )
        params.html_digest = sha256_text(view.html)
        params.previous_revision_id = cls._latest_revision_id(view, current_html)
        params.values, params.previous_values = params.previous_values, params.values
        action.params = params

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_being_undone: Action):
        cls._swap(user, params, action_being_undone)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_being_redone: Action):
        cls._swap(user, params, action_being_redone)


def register_mcp_undo_action_types() -> None:
    for action_type in (UntrackedMcpChangeActionType(), UpdateMcpPageViewActionType()):
        action_type_registry.register(action_type)
