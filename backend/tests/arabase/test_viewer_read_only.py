"""A workspace viewer sees what a member sees and changes nothing.

`REQUESTS` are the changes the interface can ask for. Each one is refused for a viewer
and then made by a member, so a request that is refused for another reason (a body that
isn't valid any more) fails as well. The other ways in follow below it.
"""

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_202_ACCEPTED,
    HTTP_401_UNAUTHORIZED,
)

from arabase.permissions.viewer_role import (
    VIEWER_ALLOWED_OPERATIONS,
    VIEWER_DENIED_OPERATIONS,
    is_viewer,
)
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.api.sessions import set_untrusted_client_session_id
from jadawel.contrib.database.field_rules.actions import (
    CreateFieldRuleActionType,
    DeleteFieldRuleActionType,
    UpdateFieldRuleActionType,
)
from jadawel.contrib.database.rows.actions import (
    CreateRowActionType,
    DeleteRowActionType,
    UpdateRowActionType,
)
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.tokens.models import TokenPermission
from jadawel.contrib.database.views.actions import UpdateViewActionType
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.models import Action
from jadawel.core.actions import UpdateApplicationActionType
from jadawel.core.cache import local_cache
from jadawel.core.exceptions import (
    PermissionDenied,
    UserInvalidWorkspacePermissionsError,
)
from jadawel.core.handler import CoreHandler
from jadawel.core.job_types import ImportApplicationsJobType
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import (
    DuplicateApplicationJob,
    ImportApplicationsJob,
    ImportExportResource,
    WorkspaceUser,
)
from jadawel.core.registries import operation_type_registry
from jadawel.core.snapshots.actions import RestoreSnapshotActionType
from jadawel.core.snapshots.handler import SnapshotHandler
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.utils import Progress
from tests.arabase.viewer_world import DB, World


@pytest.fixture
def world(data_fixture, api_client):
    return World(data_fixture, api_client)


# -- the lists -----------------------------------------------------------------


def test_every_operation_was_reviewed_for_the_viewer():
    """
    A new operation is refused for a viewer until it is in one of the lists. Put it in
    `VIEWER_ALLOWED_OPERATIONS` only if nothing that changes data checks it.
    """

    registered = set(operation_type_registry.get_types())
    reviewed = VIEWER_ALLOWED_OPERATIONS | VIEWER_DENIED_OPERATIONS

    assert registered - reviewed == set()
    assert reviewed - registered == set()
    assert not VIEWER_ALLOWED_OPERATIONS & VIEWER_DENIED_OPERATIONS


@pytest.mark.django_db
def test_an_operation_nobody_reviewed_is_refused(world, monkeypatch):
    from arabase.permissions import viewer_role

    monkeypatch.setattr(
        viewer_role,
        "VIEWER_ALLOWED_OPERATIONS",
        VIEWER_ALLOWED_OPERATIONS - {"database.table.read"},
    )

    def allowed(user):
        return CoreHandler().check_permissions(
            user,
            "database.table.read",
            workspace=world.workspace,
            context=world.table,
            raise_permission_exceptions=False,
        )

    assert allowed(world.member)
    assert not allowed(world.viewer)


@pytest.mark.django_db
def test_the_interface_gets_the_same_list(world):
    def viewer_object(user):
        return [
            entry["permissions"]
            for entry in CoreHandler().get_permissions(user, workspace=world.workspace)
            if entry["name"] == "viewer_role"
        ]

    assert viewer_object(world.viewer) == [
        {"viewer_allowed_operations": sorted(VIEWER_ALLOWED_OPERATIONS)}
    ]
    assert not any(viewer_object(world.member))
    assert not any(viewer_object(world.admin))


@pytest.mark.django_db
def test_who_is_a_viewer(world):
    assert is_viewer(world.viewer, world.workspace.id)
    assert not is_viewer(world.member, world.workspace.id)
    assert not is_viewer(world.fixture.create_user(), world.workspace.id)
    assert not is_viewer(AnonymousUser(), world.workspace.id)
    assert not is_viewer(None, world.workspace.id)


# -- REST ----------------------------------------------------------------------

# name: (method, url name, url arguments, body), the last two made from the world.
REQUESTS = {
    # Rows and fields.
    "create a row": (
        "post",
        DB + "rows:list",
        lambda w: {"table_id": w.table.id},
        lambda w: {w.name.db_column: "new"},
    ),
    "change a row": (
        "patch",
        DB + "rows:item",
        lambda w: {"table_id": w.table.id, "row_id": w.row.id},
        lambda w: {w.name.db_column: "changed"},
    ),
    "change rows": (
        "patch",
        DB + "rows:batch",
        lambda w: {"table_id": w.table.id},
        lambda w: {"items": [{"id": w.row.id, w.name.db_column: "changed"}]},
    ),
    "create rows": (
        "post",
        DB + "rows:batch",
        lambda w: {"table_id": w.table.id},
        lambda w: {"items": [{w.name.db_column: "new"}]},
    ),
    "move a row": (
        "patch",
        DB + "rows:move",
        lambda w: {"table_id": w.table.id, "row_id": w.row.id},
        lambda w: {},
    ),
    "delete a row": (
        "delete",
        DB + "rows:item",
        lambda w: {"table_id": w.table.id, "row_id": w.row.id},
        lambda w: None,
    ),
    "delete rows": (
        "post",
        DB + "rows:batch-delete",
        lambda w: {"table_id": w.table.id},
        lambda w: {"items": [w.row.id]},
    ),
    "import rows": (
        "post",
        DB + "tables:import_async",
        lambda w: {"table_id": w.table.id},
        lambda w: {"data": [["a", "b"]]},
    ),
    "create a field": (
        "post",
        DB + "fields:list",
        lambda w: {"table_id": w.table.id},
        lambda w: {"name": "New", "type": "text"},
    ),
    "change a field": (
        "patch",
        DB + "fields:item",
        lambda w: {"field_id": w.city.id},
        lambda w: {"name": "Town"},
    ),
    "duplicate a field": (
        "post",
        DB + "fields:async_duplicate",
        lambda w: {"field_id": w.city.id},
        lambda w: {},
    ),
    "change the primary field": (
        "post",
        DB + "fields:change_primary_field",
        lambda w: {"table_id": w.table.id},
        lambda w: {"new_primary_field_id": w.city.id},
    ),
    "delete a field": (
        "delete",
        DB + "fields:item",
        lambda w: {"field_id": w.city.id},
        lambda w: None,
    ),
    # Tables.
    "create a table": (
        "post",
        DB + "tables:list",
        lambda w: {"database_id": w.database.id},
        lambda w: {"name": "New"},
    ),
    "rename a table": (
        "patch",
        DB + "tables:item",
        lambda w: {"table_id": w.table.id},
        lambda w: {"name": "Renamed"},
    ),
    "order the tables": (
        "post",
        DB + "tables:order",
        lambda w: {"database_id": w.database.id},
        lambda w: {"table_ids": [w.table.id]},
    ),
    "duplicate a table": (
        "post",
        DB + "tables:async_duplicate",
        lambda w: {"table_id": w.table.id},
        lambda w: {},
    ),
    "delete a table": (
        "delete",
        DB + "tables:item",
        lambda w: {"table_id": w.table.id},
        lambda w: None,
    ),
    # Views.
    "create a view": (
        "post",
        DB + "views:list",
        lambda w: {"table_id": w.table.id},
        lambda w: {"name": "New", "type": "grid"},
    ),
    "rename a view": (
        "patch",
        DB + "views:item",
        lambda w: {"view_id": w.grid.id},
        lambda w: {"name": "Renamed"},
    ),
    "share a view": (
        "patch",
        DB + "views:item",
        lambda w: {"view_id": w.grid.id},
        lambda w: {"public": True},
    ),
    "make a new public link": (
        "post",
        DB + "views:rotate_slug",
        lambda w: {"view_id": w.grid.id},
        lambda w: {},
    ),
    "duplicate a view": (
        "post",
        DB + "views:duplicate",
        lambda w: {"view_id": w.grid.id},
        lambda w: {},
    ),
    "order the views": (
        "post",
        DB + "views:order",
        lambda w: {"table_id": w.table.id},
        lambda w: {"view_ids": [w.form.id, w.grid.id]},
    ),
    "hide a field in a view": (
        "patch",
        DB + "views:field_options",
        lambda w: {"view_id": w.grid.id},
        lambda w: {"field_options": {str(w.city.id): {"hidden": True}}},
    ),
    "change the default values of a view": (
        "patch",
        DB + "views:default_values",
        lambda w: {"view_id": w.grid.id},
        lambda w: [{"field": w.city.id, "enabled": True, "value": "x"}],
    ),
    "create a filter": (
        "post",
        DB + "views:list_filters",
        lambda w: {"view_id": w.grid.id},
        lambda w: {"field": w.city.id, "type": "contains", "value": "x"},
    ),
    "change a filter": (
        "patch",
        DB + "views:filter_item",
        lambda w: {"view_filter_id": w.filter.id},
        lambda w: {"value": "x"},
    ),
    "delete a sort": (
        "delete",
        DB + "views:sort_item",
        lambda w: {"view_sort_id": w.sort.id},
        lambda w: None,
    ),
    "delete a view": (
        "delete",
        DB + "views:item",
        lambda w: {"view_id": w.grid.id},
        lambda w: None,
    ),
    # Webhooks and tokens. The log of a webhook has complete rows, so it isn't read.
    "list the webhooks": (
        "get",
        DB + "webhooks:list",
        lambda w: {"table_id": w.table.id},
        lambda w: None,
    ),
    "read a webhook": (
        "get",
        DB + "webhooks:item",
        lambda w: {"webhook_id": w.webhook.id},
        lambda w: None,
    ),
    "create a webhook": (
        "post",
        DB + "webhooks:list",
        lambda w: {"table_id": w.table.id},
        lambda w: {
            "name": "Hook",
            "url": "https://example.com/hook",
            "include_all_events": True,
            "request_method": "POST",
        },
    ),
    "change a webhook": (
        "patch",
        DB + "webhooks:item",
        lambda w: {"webhook_id": w.webhook.id},
        lambda w: {"name": "Renamed"},
    ),
    "delete a webhook": (
        "delete",
        DB + "webhooks:item",
        lambda w: {"webhook_id": w.webhook.id},
        lambda w: None,
    ),
    "create a database token": (
        "post",
        DB + "tokens:list",
        lambda w: {},
        lambda w: {"name": "Token", "workspace": w.workspace.id},
    ),
    # Applications and snapshots.
    "create an application": (
        "post",
        "api:applications:list",
        lambda w: {"workspace_id": w.workspace.id},
        lambda w: {"name": "New", "type": "database"},
    ),
    "rename an application": (
        "patch",
        "api:applications:item",
        lambda w: {"application_id": w.database.id},
        lambda w: {"name": "Renamed"},
    ),
    "order the applications": (
        "post",
        "api:applications:order",
        lambda w: {"workspace_id": w.workspace.id},
        lambda w: {"application_ids": [w.dashboard.id, w.database.id]},
    ),
    "delete an application": (
        "delete",
        "api:applications:item",
        lambda w: {"application_id": w.database.id},
        lambda w: None,
    ),
    "create a snapshot": (
        "post",
        "api:snapshots:list",
        lambda w: {"application_id": w.database.id},
        lambda w: {"name": "Now"},
    ),
    "restore a snapshot": (
        "post",
        "api:snapshots:restore",
        lambda w: {"snapshot_id": w.snapshot.id},
        lambda w: {},
    ),
    "delete a snapshot": (
        "delete",
        "api:snapshots:item",
        lambda w: {"snapshot_id": w.snapshot.id},
        lambda w: None,
    ),
    # Dashboards.
    "create a widget": (
        "post",
        "api:dashboard:widgets:list",
        lambda w: {"dashboard_id": w.dashboard.id},
        lambda w: {"title": "New", "type": "summary"},
    ),
    "change a widget": (
        "patch",
        "api:dashboard:widgets:item",
        lambda w: {"widget_id": w.widget.id},
        lambda w: {"title": "Renamed"},
    ),
    "change what a widget reads": (
        "patch",
        "api:dashboard:data_sources:item",
        lambda w: {"data_source_id": w.widget.data_source_id},
        lambda w: {"table_id": w.table.id},
    ),
    "delete a widget": (
        "delete",
        "api:dashboard:widgets:item",
        lambda w: {"widget_id": w.widget.id},
        lambda w: None,
    ),
    "share a dashboard": (
        "post",
        "api:arabase:dashboard_share",
        lambda w: {"dashboard_id": w.dashboard.id},
        lambda w: {},
    ),
    # Application builder.
    "create a page": (
        "post",
        "api:builder:builder_id:pages:list",
        lambda w: {"builder_id": w.builder.id},
        lambda w: {"name": "New", "path": "/new"},
    ),
    "change a page": (
        "patch",
        "api:builder:pages:item",
        lambda w: {"page_id": w.page.id},
        lambda w: {"name": "Renamed"},
    ),
    "create an element": (
        "post",
        "api:builder:element:list",
        lambda w: {"page_id": w.page.id},
        lambda w: {"type": "heading"},
    ),
    "delete an element": (
        "delete",
        "api:builder:element:item",
        lambda w: {"element_id": w.element.id},
        lambda w: None,
    ),
    "create a data source": (
        "post",
        "api:builder:data_source:list",
        lambda w: {"page_id": w.page.id},
        lambda w: {},
    ),
    "change the theme": (
        "patch",
        "api:builder:builder_id:theme:update",
        lambda w: {"builder_id": w.builder.id},
        lambda w: {"primary_color": "#112233ff"},
    ),
    "create a domain": (
        "post",
        "api:builder:builder_id:domains:list",
        lambda w: {"builder_id": w.builder.id},
        lambda w: {"type": "custom", "domain_name": "shop.example.com"},
    ),
    "change an integration": (
        "patch",
        "api:integrations:item",
        lambda w: {"integration_id": w.integration.id},
        lambda w: {"name": "Mine"},
    ),
    "create an integration": (
        "post",
        "api:integrations:list",
        lambda w: {"application_id": w.builder.id},
        lambda w: {"type": "local_jadawel", "name": "New"},
    ),
    # Automations.
    "create a workflow": (
        "post",
        "api:automation:automation_id:workflows:create",
        lambda w: {"automation_id": w.automation.id},
        lambda w: {"name": "New"},
    ),
    "rename a workflow": (
        "patch",
        "api:automation:workflows:item",
        lambda w: {"workflow_id": w.workflow.id},
        lambda w: {"name": "Renamed"},
    ),
    "test a workflow": (
        "post",
        "api:automation:workflows:test",
        lambda w: {"workflow_id": w.workflow.id},
        lambda w: {},
    ),
    "publish a workflow": (
        "post",
        "api:automation:workflows:async_publish",
        lambda w: {"workflow_id": w.workflow.id},
        lambda w: {},
    ),
    "add a step": (
        "post",
        "api:automation:nodes:list",
        lambda w: {"workflow_id": w.workflow.id},
        lambda w: {
            "type": "local_jadawel_create_row",
            "reference_node_id": w.node.id,
            "position": "south",
            "output": "",
        },
    ),
    "change a step": (
        "patch",
        "api:automation:nodes:item",
        lambda w: {"node_id": w.node.id},
        lambda w: {"label": "Renamed"},
    ),
    "test a step": (
        "post",
        "api:automation:nodes:simulate_dispatch",
        lambda w: {"node_id": w.node.id},
        lambda w: {},
    ),
    "delete a workflow": (
        "delete",
        "api:automation:workflows:item",
        lambda w: {"workflow_id": w.workflow.id},
        lambda w: None,
    ),
}


@pytest.mark.django_db
@pytest.mark.parametrize("name", REQUESTS)
def test_a_viewer_changes_nothing_that_a_member_can_change(world, name):
    method, url_name, kwargs, body = REQUESTS[name]
    arguments = (method, url_name, kwargs(world), body(world))

    refused = world.request(world.viewer_token, *arguments)
    assert refused.status_code == HTTP_401_UNAUTHORIZED, refused.content
    assert refused.json()["error"] == "PERMISSION_DENIED"

    done = world.request(world.member_token, *arguments)
    assert done.status_code < 300, done.content


READS = {
    "applications": ("api:applications:list", lambda w: {}),
    "tables": (DB + "tables:list", lambda w: {"database_id": w.database.id}),
    "fields": (DB + "fields:list", lambda w: {"table_id": w.table.id}),
    "rows": (DB + "rows:list", lambda w: {"table_id": w.table.id}),
    "row history": (
        DB + "rows:history",
        lambda w: {"table_id": w.table.id, "row_id": w.row.id},
    ),
    "views": (DB + "views:list", lambda w: {"table_id": w.table.id}),
    "a grid": (DB + "views:grid:list", lambda w: {"view_id": w.grid.id}),
    "snapshots": (
        "api:snapshots:list",
        lambda w: {"application_id": w.database.id},
    ),
    "trash": ("api:trash:list", lambda w: {}),
    "trash contents": (
        "api:trash:contents",
        lambda w: {"workspace_id": w.workspace.id},
    ),
    "widgets": (
        "api:dashboard:widgets:list",
        lambda w: {"dashboard_id": w.dashboard.id},
    ),
    "dashboard data": (
        "api:dashboard:data_sources:list",
        lambda w: {"dashboard_id": w.dashboard.id},
    ),
    "elements": ("api:builder:element:list", lambda w: {"page_id": w.page.id}),
    "data sources": ("api:builder:data_source:list", lambda w: {"page_id": w.page.id}),
    "domains": (
        "api:builder:builder_id:domains:list",
        lambda w: {"builder_id": w.builder.id},
    ),
    "integrations": (
        "api:integrations:list",
        lambda w: {"application_id": w.builder.id},
    ),
    "a workflow": (
        "api:automation:workflows:item",
        lambda w: {"workflow_id": w.workflow.id},
    ),
    "workflow history": (
        "api:automation:workflows:history",
        lambda w: {"workflow_id": w.workflow.id},
    ),
    "steps": ("api:automation:nodes:list", lambda w: {"workflow_id": w.workflow.id}),
    "notifications": (
        "api:notifications:list",
        lambda w: {"workspace_id": w.workspace.id},
    ),
}


@pytest.mark.django_db
@pytest.mark.parametrize("name", READS)
def test_a_viewer_reads_what_a_member_reads(world, name):
    url_name, kwargs = READS[name]
    as_viewer = world.request(world.viewer_token, "get", url_name, kwargs(world))
    as_member = world.request(world.member_token, "get", url_name, kwargs(world))

    assert as_viewer.status_code == HTTP_200_OK, as_viewer.content

    assert as_viewer.json() == as_member.json()


@pytest.mark.django_db
def test_a_viewer_does_not_duplicate_an_application(world):
    with pytest.raises(UserInvalidWorkspacePermissionsError):
        CoreHandler().duplicate_application(world.viewer, world.database)

    # The request only starts a job, so it asks as well.
    request = (
        "post",
        "api:applications:async_duplicate",
        {"application_id": world.database.id},
    )
    refused = world.request(world.viewer_token, *request)
    assert refused.status_code == HTTP_401_UNAUTHORIZED, refused.content
    assert refused.json()["error"] == "PERMISSION_DENIED"
    assert not DuplicateApplicationJob.objects.exists()
    with patch("jadawel.core.jobs.handler.run_async_job"):
        started = world.request(world.member_token, *request)
    assert started.status_code == HTTP_202_ACCEPTED, started.content


@pytest.mark.django_db
def test_a_viewer_does_not_import_applications(world):
    """Exporting is open to them, and used to be all that an import asked for."""

    resource = ImportExportResource.objects.create(
        created_by=world.viewer, original_name="export.zip", is_valid=True
    )
    workspace = {"workspace_id": world.workspace.id}
    upload = ("post", "api:workspaces:import_workspace_upload_file", workspace)
    start = ("post", "api:workspaces:import_workspace_async", workspace)
    body = {"resource_id": resource.id}

    for arguments in (upload, (*start, body)):
        refused = world.request(world.viewer_token, *arguments)
        assert refused.status_code == HTTP_401_UNAUTHORIZED, refused.content
    # Neither does a job that was waiting when they became one.
    job = ImportApplicationsJob(
        user=world.viewer, workspace_id=world.workspace.id, resource=resource
    )
    with pytest.raises(UserInvalidWorkspacePermissionsError):
        ImportApplicationsJobType().run(job, Progress(100))

    assert world.request(world.member_token, *upload).json()["error"] == (
        "ERROR_INVALID_FILE"
    )


@pytest.mark.django_db
def test_a_snapshot_made_by_a_viewer_can_be_restored(world):
    """The rights of who restores it count, not of who made it."""

    snapshot = SnapshotHandler().create(world.database.id, world.member, "Mine")
    SnapshotHandler().perform_create(snapshot, Progress(100))
    world.set_role(world.member, "VIEWER")

    restored = RestoreSnapshotActionType.do(world.admin, snapshot, Progress(100))
    assert restored.workspace_id == world.workspace.id
    with pytest.raises(UserInvalidWorkspacePermissionsError):
        RestoreSnapshotActionType.do(world.member, snapshot, Progress(100))


@pytest.mark.django_db
def test_a_viewer_does_not_restore_or_empty_the_trash(world):
    TrashHandler.trash(world.admin, world.workspace, world.database, world.table)
    item = {
        "trash_item_id": world.table.id,
        "trash_item_type": "table",
    }

    restored = world.request(
        world.viewer_token, "patch", "api:trash:restore", body=item
    )
    emptied = world.request(
        world.viewer_token,
        "delete",
        "api:trash:contents",
        {"workspace_id": world.workspace.id},
    )

    assert restored.status_code == HTTP_401_UNAUTHORIZED
    assert emptied.status_code == HTTP_401_UNAUTHORIZED
    world.table.refresh_from_db()
    assert world.table.trashed
    assert (
        world.request(
            world.member_token, "patch", "api:trash:restore", body=item
        ).status_code
        == 204
    )


@pytest.mark.django_db
def test_a_viewer_does_not_stop_a_run(world):
    history = world.fixture.create_automation_workflow_history(
        workflow=world.workflow, original_workflow=world.workflow
    )

    response = world.request(
        world.viewer_token,
        "post",
        "api:automation:history:cancel_workflow_history",
        {"workflow_history_id": history.id},
    )

    assert response.status_code == HTTP_401_UNAUTHORIZED, response.content


@pytest.mark.django_db
def test_a_viewer_does_not_invite_or_manage_people(world):
    invited = world.request(
        world.viewer_token,
        "post",
        "api:workspaces:invitations:list",
        {"workspace_id": world.workspace.id},
        {
            "email": "new@example.com",
            "permissions": "MEMBER",
            "base_url": "http://localhost:3000/invite",
        },
    )
    own = WorkspaceUser.objects.get(user=world.viewer, workspace=world.workspace)
    promoted = world.request(
        world.viewer_token,
        "patch",
        "api:workspaces:users:item",
        {"workspace_user_id": own.id},
        {"permissions": "ADMIN"},
    )

    assert invited.status_code == 400, invited.content
    assert invited.json()["error"] == "ERROR_USER_INVALID_GROUP_PERMISSIONS"
    assert promoted.json()["error"] == "ERROR_USER_INVALID_GROUP_PERMISSIONS"
    own.refresh_from_db()
    assert own.permissions == "VIEWER"


@pytest.mark.django_db
def test_a_viewer_keeps_what_is_theirs(world):
    exported = world.request(
        world.viewer_token,
        "post",
        DB + "export:export_table",
        {"table_id": world.table.id},
        {"exporter_type": "csv", "view_id": world.grid.id},
    )
    created = world.request(
        world.viewer_token, "post", "api:workspaces:list", body={"name": "Mine"}
    )
    renamed = world.request(
        world.viewer_token, "patch", "api:user:account", body={"first_name": "Huda"}
    )
    left = world.request(
        world.viewer_token,
        "post",
        "api:workspaces:leave",
        {"workspace_id": world.workspace.id},
    )

    assert exported.status_code == HTTP_200_OK, exported.content
    assert created.status_code == HTTP_200_OK, created.content
    assert renamed.status_code == HTTP_200_OK, renamed.content
    assert left.status_code == 204, left.content
    assert not WorkspaceUser.objects.filter(
        user=world.viewer, workspace=world.workspace
    ).exists()


# -- what they did before they became a viewer ---------------------------------


@pytest.mark.django_db
def test_a_viewer_does_not_undo_what_they_did_as_a_member(world):
    session = "session-1"
    set_untrusted_client_session_id(world.member, session)
    UpdateRowActionType.do(
        world.member, world.table, world.row.id, {world.name.db_column: "changed"}
    )
    created = CreateRowActionType.do(
        world.member, world.table, {world.name.db_column: "new"}
    )
    DeleteRowActionType.do(world.member, world.table, world.other_row.id)
    UpdateViewActionType.do(world.member, world.grid, name="Renamed")
    UpdateApplicationActionType.do(world.member, world.dashboard, name="Renamed")
    world.set_role(world.member, "VIEWER")

    done = Action.objects.filter(user=world.member, session=session).count()
    assert done == 5
    scopes = [action.scope for action in Action.objects.filter(session=session)]
    for _ in range(done):
        for action in ActionHandler.undo(world.member, scopes, session):
            assert action.error is not None, action.type

    assert world.value() == "changed"
    assert world.model.objects.filter(id=created.id).exists()
    assert not world.model.objects.filter(id=world.other_row.id).exists()
    world.grid.refresh_from_db()
    world.dashboard.refresh_from_db()
    assert world.grid.name == world.dashboard.name == "Renamed"


@pytest.mark.django_db
@pytest.mark.parametrize("step", ["undo", "redo"])
@pytest.mark.parametrize(
    "action_type",
    [CreateFieldRuleActionType, UpdateFieldRuleActionType, DeleteFieldRuleActionType],
)
def test_a_viewer_does_not_undo_or_redo_a_field_rule(world, action_type, step):
    params = SimpleNamespace(table_id=world.table.id)

    with pytest.raises(UserInvalidWorkspacePermissionsError):
        getattr(action_type, step)(world.viewer, params, None)


@pytest.mark.django_db
def test_a_viewer_does_not_redo_what_they_undid_as_a_member(world):
    set_untrusted_client_session_id(world.member, "session-1")
    UpdateRowActionType.do(
        world.member, world.table, world.row.id, {world.name.db_column: "changed"}
    )
    scopes = [Action.objects.get().scope]
    ActionHandler.undo(world.member, scopes, "session-1")
    assert world.value() == "first"
    world.set_role(world.member, "VIEWER")

    (action,) = ActionHandler.redo(world.member, scopes, "session-1")

    assert action.error is not None
    assert world.value() == "first"


@pytest.mark.django_db
def test_a_database_token_of_a_viewer_only_reads(world, api_client):
    token = world.fixture.create_token(user=world.member, workspace=world.workspace)
    for kind in ("create", "read", "update", "delete"):
        TokenPermission.objects.create(token=token, type=kind)
    world.set_role(world.member, "VIEWER")
    auth = {"HTTP_AUTHORIZATION": f"Token {token.key}"}
    rows = reverse(DB + "rows:list", kwargs={"table_id": world.table.id})
    row = reverse(
        DB + "rows:item", kwargs={"table_id": world.table.id, "row_id": world.row.id}
    )
    fields = reverse(DB + "fields:list", kwargs={"table_id": world.table.id})
    values = {world.name.db_column: "changed"}

    assert api_client.get(rows, **auth).status_code == HTTP_200_OK
    for response in (
        api_client.post(rows, values, format="json", **auth),
        api_client.patch(row, values, format="json", **auth),
        api_client.delete(row, **auth),
        api_client.post(fields, {"name": "New", "type": "text"}, format="json", **auth),
    ):
        assert response.status_code == HTTP_401_UNAUTHORIZED, response.content
    assert world.value() == "first"
    assert world.model.objects.count() == 2


@pytest.mark.django_db
def test_a_viewer_may_only_throw_a_token_away(world):
    token = world.fixture.create_token(user=world.viewer, workspace=world.workspace)
    item = (DB + "tokens:item", {"token_id": token.id})

    for body in ({"name": "Renamed"}, {"rotate_key": True}):
        response = world.request(world.viewer_token, "patch", *item, body)
        assert response.status_code == HTTP_401_UNAUTHORIZED, response.content
    assert world.request(world.viewer_token, "delete", *item).status_code == 204


@pytest.mark.django_db
def test_a_viewer_does_not_undo_what_their_assistant_did(world):
    endpoint = world.fixture.create_mcp_endpoint(
        user=world.member, workspace=world.workspace
    )
    tool = mcp_tool_registry.get("update_rows")
    rows = [{"id": world.row.id, "Name": "changed"}]
    mcp_tool_registry.call_sync(
        tool, endpoint, tool.input_schema(table_id=world.table.id, rows=rows)
    )
    assert world.value() == "changed"
    changes = ("api:arabase:mcp_endpoint_changes", {"endpoint_id": endpoint.id})
    listed = world.request(world.member_token, "get", *changes).json()["changes"]
    world.set_role(world.member, "VIEWER")

    response = world.request(
        world.member_token,
        "post",
        *changes,
        {"change_id": listed[0]["id"], "command": "undo"},
    )

    assert response.json()["status"] == "refused", response.content
    assert response.json()["reason"] == "no_permission"
    assert world.value() == "changed"


# -- acting for a person who is a viewer ---------------------------------------


@pytest.mark.django_db
def test_a_step_that_acts_for_a_viewer_reads_but_does_not_write(world):
    """
    A published automation runs without anybody signed in, but its rows are read and
    written by the person of its integration.
    """

    from jadawel.test_utils.pytest_conftest import FakeDispatchContext

    integration = world.fixture.create_local_jadawel_integration(
        application=world.automation, user=world.member, authorized_user=world.member
    )
    read = world.fixture.create_local_jadawel_list_rows_service(
        integration=integration, table=world.table
    )
    write = world.fixture.create_local_jadawel_upsert_row_service(
        integration=integration, table=world.table
    )
    write.field_mappings.create(field=world.name, value="'made by a step'")

    def dispatch(service):
        local_cache.clear()
        service_type = service.get_type()
        context = FakeDispatchContext()
        values = service_type.resolve_service_formulas(service, context)
        return service_type.dispatch_data(service, values, context)

    dispatch(write)
    assert world.model.objects.count() == 3

    world.set_role(world.member, "VIEWER")

    assert len(dispatch(read)["results"]) == 3
    with pytest.raises((PermissionDenied, UserInvalidWorkspacePermissionsError)):
        dispatch(write)
    assert world.model.objects.count() == 3


# -- guests --------------------------------------------------------------------


@pytest.mark.django_db
def test_a_viewer_with_an_editor_grant_is_a_viewer(world):
    """A grant is only read for a guest, so it gives a viewer nothing."""

    TableGrant.objects.create(
        workspace_user=WorkspaceUser.objects.get(user=world.viewer),
        table=world.table,
        level=TableAccessLevel.EDITOR,
    )

    with pytest.raises(UserInvalidWorkspacePermissionsError):
        RowHandler().create_row(
            world.viewer, world.table, {world.name.db_column: "new"}
        )
    assert ViewHandler().get_view_as_user(world.viewer, world.grid.id)


@pytest.mark.django_db
def test_a_guest_who_edits_still_edits(world):
    guest, _ = world.add_user("GUEST")
    TableGrant.objects.create(
        workspace_user=WorkspaceUser.objects.get(user=guest),
        table=world.table,
        level=TableAccessLevel.EDITOR,
    )

    RowHandler().create_row(guest, world.table, {world.name.db_column: "new"})

    assert world.model.objects.count() == 3
