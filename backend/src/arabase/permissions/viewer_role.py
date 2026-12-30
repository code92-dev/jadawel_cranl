"""The fork's read-only workspace role, VIEWER (#36).

Upstream's OSS permission model only has ADMIN and MEMBER; the richer role
system lived in the enterprise plugin this fork deletes. This module adds a
third workspace membership role as an additive permission manager:

* the role is stored on the existing ``WorkspaceUser.permissions`` CharField
  (a plain string, so no schema change and no migration);
* a viewer sees everything a member sees and changes nothing. The manager is an
  allowlist: an operation that isn't in `VIEWER_ALLOWED_OPERATIONS` is refused, so
  one that is added later stays out of reach until somebody looked at it;
* what is allowed falls through to the core ``basic`` manager, and so does every
  operation of anyone with another role.

Every operation type is in one of the two lists below, and
``tests/arabase/test_viewer_read_only.py`` fails when a new one is in neither. Only
the first list decides anything. The second one is the record that somebody
reviewed the operation and found that it changes something.

An operation only counts as reading when it is not the sole check in front of a
write. Two ways to change a row are not guarded by an operation at all and are
closed next to this module: the link of an edit row field (`edit_row_links.py`) and
a form that isn't shared with the public.

The manager is inserted before ``basic`` in ``settings.PERMISSION_MANAGERS``
from ``ArabaseConfig.ready()``, so no core file is edited.
"""

from typing import Any, FrozenSet, Iterable, Set

from django.contrib.auth import get_user_model

from arabase.permissions.table_grants import workspace_roles
from jadawel.core.exceptions import UserInvalidWorkspacePermissionsError
from jadawel.core.models import WorkspaceUser
from jadawel.core.registries import PermissionManagerType
from jadawel.core.subjects import UserSubjectType

WORKSPACE_USER_PERMISSION_VIEWER = "VIEWER"

# Operation type names (not classes) so this module never has to import from
# `contrib.database` and risk a circular import at app load time.
VIEWER_ALLOWED_OPERATIONS: FrozenSet[str] = frozenset(
    {
        # The person's own account. A workspace of their own is not a change to
        # this one.
        "create_workspace",
        "list_workspaces",
        "workspace.list_notifications",
        "workspace.clear_notification",
        "workspace.mark_notification_as_read",
        # Workspace.
        "workspace.read",
        "workspace.list_applications",
        "workspace.read_trash",
        "workspace.export",
        # An assistant that reads for them. It only gets the tools that read, see
        # `arabase.mcp.viewer_tools`.
        "workspace.create_mcp_endpoint",
        "workspace.mcp_endpoint.read",
        "workspace.mcp_endpoint.update",
        "workspace.mcp_endpoint.delete",
        # A token from before they became a viewer keeps reading. Its writes run as
        # this person, so they are refused.
        "workspace.token.read",
        "workspace.token.use",
        # Applications.
        "application.read",
        "application.read_trash",
        "application.list_snapshots",
        "application.list_integrations",
        "application.integration.read",
        "application.list_user_sources",
        "application.user_source.read",
        # Looking at the preview of an application as one of its users.
        "application.user_source.login",
        "application.user_source.authenticate",
        # Automations and their history.
        "automation.list_workflows",
        "automation.workflow.read",
        "automation.workflow.list_nodes",
        "automation.node.read",
        # Application builder. A data source only reads, a workflow action doesn't.
        "builder.list_domains",
        "builder.domain.read",
        "builder.list_pages",
        "builder.page.read",
        "builder.page.list_data_sources",
        "builder.page.data_source.read",
        "builder.page.data_source.dispatch",
        "builder.page.list_elements",
        "builder.page.element.read",
        "builder.page.list_workflow_actions",
        "builder.page.workflow_action.read",
        # Dashboards.
        "dashboard.list_data_sources",
        "dashboard.data_source.read",
        "dashboard.data_source.dispatch",
        "dashboard.list_widgets",
        "dashboard.widget.read",
        # Tables, fields and rows.
        "database.list_tables",
        "database.table.read",
        "database.table.listen_to_all",
        "database.table.list_fields",
        "database.table.field.read",
        "database.table.field_rules.read_field_rules",
        "database.table.formula.type",
        "database.table.list_rows",
        "database.table.list_row_names",
        "database.table.read_row",
        "database.table.read_adjacent_row",
        "database.table.read_row_history",
        "database.table.run_export",
        "database.data_sync.get",
        "database.data_sync.list_jobs",
        "database.data_sync.list_properties",
        # Views.
        "database.table.list_views",
        "database.table.read_view_order",
        "database.table.view.read",
        "database.table.view.list_rows",
        "database.table.view.read_row",
        "database.table.view.read_adjacent_row",
        "database.table.view.list_fields",
        "database.table.view.read_field_options",
        "database.table.view.read_default_values",
        "database.table.view.list_filter",
        "database.table.view.filter.read",
        "database.table.view.filter_group.read",
        "database.table.view.list_sort",
        "database.table.view.sort.read",
        "database.table.view.list_group_bys",
        "database.table.view.group_by.read",
        "database.table.view.list_decoration",
        "database.table.view.decoration.read",
        "database.table.view.list_aggregations",
        "database.table.view.read_aggregation",
        "database.table.view.list_comments",
        "database.table.view.can_receive_notification_on_submit_form_view",
    }
)

# Reviewed, and refused. See the module docstring for what this list is for.
VIEWER_DENIED_OPERATIONS: FrozenSet[str] = frozenset(
    {
        # Instance settings and who is in the workspace. Members can't do most of
        # these either.
        "settings.update",
        "invitation.delete",
        "invitation.read",
        "invitation.update",
        "workspace.create_invitation",
        "workspace.list_invitations",
        "workspace.list_workspace_users",
        "workspace_user.delete",
        "workspace_user.update",
        # Workspace.
        "workspace.update",
        "workspace.delete",
        "workspace.restore",
        "workspace.empty_trash",
        "workspace.create_application",
        "workspace.order_applications",
        "workspace.run_airtable_import",
        "workspace.create_token",
        "workspace.token.update",
        # Applications.
        "application.update",
        "application.delete",
        "application.duplicate",
        "application.restore",
        "application.empty_trash",
        "application.create_snapshot",
        "application.snapshot.delete",
        "application.snapshot.restore",
        "application.create_integration",
        "application.order_integrations",
        "application.integration.update",
        "application.integration.delete",
        "application.integration.restore",
        "application.create_user_source",
        "application.order_user_sources",
        "application.user_source.update",
        "application.user_source.delete",
        # Automations. Starting or cancelling a run takes `workflow.update`.
        "automation.create_workflow",
        "automation.order_workflows",
        "automation.publish_workflow",
        "automation.workflow.update",
        "automation.workflow.delete",
        "automation.workflow.duplicate",
        "automation.workflow.restore",
        "automation.workflow.create_node",
        "automation.workflow.order_nodes",
        "automation.node.update",
        "automation.node.delete",
        "automation.node.duplicate",
        "automation.node.restore",
        # Application builder.
        "builder.create_domain",
        "builder.order_domains",
        "builder.domain.update",
        "builder.domain.delete",
        "builder.domain.restore",
        "builder.domain.publish",
        "builder.theme.update",
        "builder.create_page",
        "builder.order_pages",
        "builder.page.update",
        "builder.page.delete",
        "builder.page.duplicate",
        "builder.page.restore",
        "builder.page.create_data_source",
        "builder.page.order_data_sources",
        "builder.page.data_source.update",
        "builder.page.data_source.delete",
        "builder.page.data_source.restore",
        "builder.page.create_element",
        "builder.page.order_elements",
        "builder.page.element.update",
        "builder.page.element.delete",
        "builder.page.element.restore",
        "builder.page.create_workflow_action",
        "builder.page.workflow_action.order",
        "builder.page.workflow_action.update",
        "builder.page.workflow_action.delete",
        "builder.page.workflow_action.restore",
        "builder.page.workflow_action.dispatch",
        # Dashboards.
        "dashboard.create_data_source",
        "dashboard.data_source.update",
        "dashboard.data_source.delete",
        "dashboard.create_widget",
        "dashboard.widget.update",
        "dashboard.widget.delete",
        "dashboard.widget.restore",
        # Tables, fields and rows.
        "database.create_table",
        "database.order_tables",
        "database.table.update",
        "database.table.delete",
        "database.table.duplicate",
        "database.table.restore",
        "database.table.create_field",
        "database.table.field.update",
        "database.table.field.delete",
        "database.table.field.delete_related_link_row_field",
        "database.table.field.duplicate",
        "database.table.field.restore",
        "database.table.field.write_values",
        "database.table.field.submit_anonymous_values",
        "database.table.field_rules.set_field_rules",
        "database.table.create_row",
        "database.table.update_row",
        "database.table.move_row",
        "database.table.delete_row",
        "database.table.restore_row",
        "database.table.import_rows",
        "database.data_sync.sync_table",
        # A webhook keeps what it sent, and that is read as nobody in particular.
        "database.table.list_webhooks",
        "database.table.webhook.read",
        "database.table.create_webhook",
        "database.table.webhook.update",
        "database.table.webhook.delete",
        "database.table.webhook.test_trigger",
        # Views.
        "database.table.create_view",
        "database.table.create_public_view",
        "database.table.create_and_use_personal_view",
        "database.table.order_views",
        "database.table.view.update",
        "database.table.view.update_public",
        "database.table.view.update_slug",
        "database.table.view.delete",
        "database.table.view.duplicate",
        "database.table.view.restore",
        "database.table.view.create_row",
        "database.table.view.update_row",
        "database.table.view.delete_row",
        "database.table.view.update_field_options",
        "database.table.view.update_default_values",
        "database.table.view.create_filter",
        "database.table.view.filter.update",
        "database.table.view.filter.delete",
        "database.table.view.create_filter_group",
        "database.table.view.filter_group.update",
        "database.table.view.filter_group.delete",
        "database.table.view.create_sort",
        "database.table.view.sort.update",
        "database.table.view.sort.delete",
        "database.table.view.prioritize_sortings",
        "database.table.view.create_group_by",
        "database.table.view.group_by.update",
        "database.table.view.group_by.delete",
        "database.table.view.prioritize_group_bys",
        "database.table.view.create_decoration",
        "database.table.view.decoration.update",
        "database.table.view.decoration.delete",
        "database.table.view.create_comment",
        "database.table.view.update_comment",
        "database.table.view.delete_comment",
        "database.table.view.restore_comment",
    }
)


def viewer_ids(
    workspace_id: int, user_ids: Iterable[int], include_trash: bool = False
) -> Set[int]:
    """The users among `user_ids` that are a viewer of the workspace."""

    user_ids = set(user_ids)
    roles = workspace_roles(workspace_id, user_ids, include_trash)
    return {
        user_id
        for user_id in user_ids
        if roles.get(user_id) == WORKSPACE_USER_PERMISSION_VIEWER
    }


def is_viewer(user: Any, workspace_id: int) -> bool:
    """Whether the actor is a person with the VIEWER role in the workspace."""

    # A visitor and a user of a published application aren't members of anything.
    return isinstance(user, get_user_model()) and bool(
        viewer_ids(workspace_id, [user.id])
    )


def is_viewer_now(user_id: int, workspace_id: int) -> bool:
    """
    The same without the request cache, for what runs outside of a request: there the
    cache isn't emptied, and would keep answering with an earlier role.
    """

    return WorkspaceUser.objects.filter(
        user_id=user_id,
        workspace_id=workspace_id,
        permissions=WORKSPACE_USER_PERMISSION_VIEWER,
    ).exists()


def viewer_workspace_ids(user_id: int) -> Set[int]:
    """The workspaces in which the person is a viewer now. Isn't cached either."""

    return set(
        WorkspaceUser.objects.filter(
            user_id=user_id, permissions=WORKSPACE_USER_PERMISSION_VIEWER
        ).values_list("workspace_id", flat=True)
    )


class ViewerRolePermissionManagerType(PermissionManagerType):
    """Refuses everything that changes something for VIEWER workspace members."""

    type = "viewer_role"
    supported_actor_types = [UserSubjectType.type]

    def check_multiple_permissions(self, checks, workspace=None, include_trash=False):
        if workspace is None:
            return {}

        gated_checks = [
            check
            for check in checks
            if check.operation_name not in VIEWER_ALLOWED_OPERATIONS
        ]
        if not gated_checks:
            return {}

        viewers = viewer_ids(
            workspace.id, {check.actor.id for check in gated_checks}, include_trash
        )
        return {
            check: UserInvalidWorkspacePermissionsError(
                check.actor, workspace, check.operation_name
            )
            for check in gated_checks
            if check.actor.id in viewers
        }

    def get_table_payload_restriction(self, user, table):
        """Core hook: see `edit_row_links.py`."""

        from arabase.permissions.edit_row_links import get_viewer_restriction

        return get_viewer_restriction(user, table)

    def get_permissions_object(self, actor, workspace=None, include_trash=False):
        """
        The allowlist itself, so that the interface refuses what the server refuses,
        also an operation that only one of the two knows.
        """

        if workspace is None or not viewer_ids(workspace.id, [actor.id], include_trash):
            return None
        return {"viewer_allowed_operations": sorted(VIEWER_ALLOWED_OPERATIONS)}
