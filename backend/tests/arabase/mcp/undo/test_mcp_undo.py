"""Undo and redo of what an assistant changes over MCP.

The calls go through the real MCP server, so the undo session, the protection
boundary and the answers are the ones a client gets.
"""

import json
from threading import Event, Thread

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

import pytest
from asgiref.sync import async_to_sync
from mcp.shared.memory import (
    create_connected_server_and_client_session as client_session,
)

from arabase.mcp.page import services as page_services
from arabase.mcp.protection.artifact_commands import (
    approve_artifact_draft,
    submit_mcp_page_change,
)
from arabase.mcp.protection.models import MCPProtectedField
from arabase.mcp.protection.policy_state import get_mcp_protection_policy_state
from arabase.mcp.tool_catalog import GROUP_UNDO
from arabase.mcp.undo import guards
from arabase.mcp.undo.guards import (
    _GUARDS,
    _TOOLS,
    Replay,
    check_replay,
    is_undoable,
)
from arabase.mcp.undo.session import (
    REPLAY_TOOLS,
    mcp_undo_session,
    mcp_undo_session_id,
)
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from arabase.views.app.access import view_digest
from arabase.views.app.handler import PageAppHandler
from arabase.views.models import HtmlPageView
from jadawel.api.sessions import set_untrusted_client_session_id
from jadawel.contrib.database.fields.actions import UpdateFieldActionType
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.mcp import services as database_services
from jadawel.contrib.database.rows.actions import (
    CreateRowsActionType,
    UpdateRowsActionType,
)
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.models import RowHistory
from jadawel.contrib.database.table.handler import TableHandler
from jadawel.contrib.database.table.models import Table
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.models import Action
from jadawel.core.cache import local_cache
from jadawel.core.mcp import JadawelMCPServer, current_endpoint
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import WorkspaceUser

PAGE_V1 = "<!doctype html><body><h1>v1</h1></body>"
PAGE_V2 = "<!doctype html><body><h1>v2</h1></body>"

database_vault = override_settings(
    MCP_PROTECTION_VAULT="auto",
    MCP_PROTECTION_REDIS_URL="",
    MCP_PROTECTION_ALLOW_SHARED_REDIS=False,
)


def call_raw(endpoint, name, /, **arguments):
    async def inner():
        async with client_session(JadawelMCPServer()._mcp_server) as client:
            return await client.call_tool(name, arguments)

    endpoint = MCPEndpoint.objects.select_related("user__profile", "workspace").get(
        id=endpoint.id
    )
    token = current_endpoint.set(endpoint)
    try:
        with transaction.atomic():
            return async_to_sync(inner)()
    finally:
        current_endpoint.reset(token)
        # The next call or check is another request.
        local_cache.clear()


def call(endpoint, name, /, **arguments):
    result = call_raw(endpoint, name, **arguments)
    assert result.isError is False, result.content[0].text
    text = result.content[0].text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def run(endpoint, name, args):
    """Calls a tool that isn't offered to clients yet, through the same boundary."""

    tool = mcp_tool_registry.get(name)
    try:
        with transaction.atomic():
            return mcp_tool_registry.call_sync(
                tool, endpoint, tool.input_schema(**args)
            )
    finally:
        local_cache.clear()


class Setup:
    def __init__(self, data_fixture):
        self.data_fixture = data_fixture
        self.user = data_fixture.create_user()
        self.workspace = data_fixture.create_workspace(user=self.user)
        self.database = data_fixture.create_database_application(
            workspace=self.workspace
        )
        self.table = data_fixture.create_database_table(database=self.database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        self.city = data_fixture.create_text_field(table=self.table, name="City")
        self.endpoint = self.create_endpoint()
        self.colleague = data_fixture.create_user()
        data_fixture.create_user_workspace(
            workspace=self.workspace, user=self.colleague, permissions="ADMIN"
        )

    def create_endpoint(self, **kwargs):
        kwargs = {"user": self.user, "workspace": self.workspace, **kwargs}
        return self.data_fixture.create_mcp_endpoint(**kwargs)

    def rows(self, table=None):
        model = (table or self.table).get_model()
        return [
            (
                getattr(row, self.name.db_column),
                getattr(row, self.city.db_column),
            )
            for row in model.objects.order_by("id")
        ]

    def create(self, *names, endpoint=None):
        created = call(
            endpoint or self.endpoint,
            "create_rows",
            table_id=self.table.id,
            rows=[{"Name": name} for name in names],
        )
        return [row["id"] for row in created]

    def update(self, row_id, **values):
        return call(
            self.endpoint,
            "update_rows",
            table_id=self.table.id,
            rows=[{"id": row_id, **values}],
        )

    def edit_as_colleague(self, row_id, field, value):
        RowHandler().update_rows(
            self.colleague, self.table, [{"id": row_id, field.db_column: value}]
        )

    def protect(self, field, endpoint=None):
        MCPProtectedField.objects.create(
            policy=(endpoint or self.endpoint).arabase_protection_policy, field=field
        )

    def undo(self, endpoint=None, **arguments):
        return call(endpoint or self.endpoint, "undo", **arguments)

    def redo(self, endpoint=None):
        return call(endpoint or self.endpoint, "redo")

    def assert_refused(self, reason, answer=None):
        answer = answer or self.undo()
        assert (answer["status"], answer.get("reason")) == ("refused", reason)
        assert answer["message"].startswith("Nothing was changed.")


@pytest.fixture
def setup(data_fixture):
    return Setup(data_fixture)


# -- rows ---------------------------------------------------------------------


@pytest.mark.django_db
def test_rows_are_created_updated_and_deleted_and_all_of_it_undone(setup):
    first, second = setup.create("A", "B")
    setup.update(first, Name="A2", City="Riyadh")
    call(setup.endpoint, "delete_rows", table_id=setup.table.id, row_ids=[second])
    assert setup.rows() == [("A2", "Riyadh")]

    answer = setup.undo()
    assert answer == {
        "status": "undone",
        "changes": [
            {
                "change": "delete_rows",
                "table_id": setup.table.id,
                "row_count": 1,
                "row_ids": [second],
            }
        ],
    }
    assert setup.rows() == [("A2", "Riyadh"), ("B", None)]
    assert setup.undo()["changes"][0]["change"] == "update_rows"
    assert setup.rows() == [("A", None), ("B", None)]
    assert setup.undo()["changes"][0]["change"] == "create_rows"
    assert setup.rows() == []
    assert setup.undo() == {"status": "nothing_to_undo", "changes": []}

    assert setup.redo()["status"] == "redone"
    assert setup.rows() == [("A", None), ("B", None)]
    assert setup.redo()["changes"][0]["change"] == "update_rows"
    assert setup.redo()["changes"][0]["change"] == "delete_rows"
    assert setup.rows() == [("A2", "Riyadh")]
    assert setup.redo() == {"status": "nothing_to_redo", "changes": []}

    # Once more, over the params that the first round rewrote.
    for _ in range(3):
        assert setup.undo()["status"] == "undone"
    assert setup.rows() == []


@pytest.mark.django_db
def test_nothing_is_redone_after_another_change(setup):
    setup.create("A")
    setup.undo()
    setup.create("B")
    assert setup.redo()["status"] == "nothing_to_redo"
    assert [name for name, _ in setup.rows()] == ["B"]


@pytest.mark.django_db
def test_an_undo_shows_in_the_row_history(setup):
    (row,) = setup.create("A")
    setup.update(row, Name="B")
    setup.undo()

    entries = RowHistory.objects.filter(table=setup.table, row_id=row).order_by("id")
    assert [(e.user_id, e.action_command_type) for e in entries][-2:] == [
        (setup.user.id, "DO"),
        (setup.user.id, "UNDO"),
    ]


# -- whose changes --------------------------------------------------------------


@pytest.mark.django_db
def test_only_the_changes_of_the_same_connection_are_undone(setup, data_fixture):
    other_endpoint = setup.create_endpoint()
    other_workspace = data_fixture.create_workspace(user=setup.user)
    elsewhere = setup.create_endpoint(workspace=other_workspace)
    setup.create("A")

    # The person's own work, in a browser tab and through the REST API.
    person = get_user_model().objects.get(id=setup.user.id)
    values = [{setup.name.db_column: "by hand"}]
    CreateRowsActionType.do(person, setup.table, values)
    set_untrusted_client_session_id(person, "browser-tab")
    CreateRowsActionType.do(person, setup.table, values)

    for endpoint in (other_endpoint, elsewhere):
        assert setup.undo(endpoint)["status"] == "nothing_to_undo"
    assert ActionHandler.undo(setup.colleague, [], "mcp-" + str(setup.endpoint.id)) == (
        []
    )
    assert setup.undo()["status"] == "undone"
    assert setup.undo()["status"] == "nothing_to_undo"
    assert [name for name, _ in setup.rows()] == ["by hand", "by hand"]

    # Nor does Ctrl+Z in the browser reach what the assistant did.
    setup.create("B")
    ActionHandler.undo(person, [], "browser-tab")
    assert [name for name, _ in setup.rows()] == ["by hand", "B"]


@pytest.mark.django_db
def test_an_action_of_another_workspace_in_the_session_is_refused(setup, data_fixture):
    """It can't get there through a tool, so this is only a second lock."""

    other = Setup(data_fixture)
    data_fixture.create_user_workspace(workspace=other.workspace, user=setup.user)
    with mcp_undo_session(setup.endpoint, "7c9e6679-7425-40de-944b-e07fc1f90ae7"):
        CreateRowsActionType.do(
            setup.endpoint.user, other.table, [{other.name.db_column: "A"}]
        )
    setup.assert_refused("missing")
    assert len(other.rows()) == 1


# -- one call is undone as a whole ---------------------------------------------


@pytest.mark.django_db
@override_settings(MAX_UNDOABLE_ACTIONS_PER_ACTION_GROUP=1)
def test_one_call_with_several_changes_is_undone_together(setup):
    call(
        setup.endpoint,
        "create_table",
        database_id=setup.database.id,
        name="Orders",
        fields=[{"name": f"F{i}", "type": "text"} for i in range(4)],
    )
    table = Table.objects.get(name="Orders")

    answer = setup.undo()
    assert [c["change"] for c in answer["changes"]] == ["create_field"] * 4 + [
        "create_table"
    ]
    assert not Table.objects.filter(id=table.id).exists()

    assert setup.redo()["status"] == "redone"
    assert Table.objects.filter(id=table.id).exists()
    assert table.field_set.count() == 5


@pytest.mark.django_db
def test_a_call_is_undone_completely_or_not_at_all(setup):
    run(
        setup.endpoint,
        "create_fields",
        {
            "table_id": setup.table.id,
            "fields": [{"name": "X", "type": "text"}, {"name": "Y", "type": "text"}],
        },
    )
    (row,) = setup.create("A")
    # Undone last, after Y has already gone to the trash.
    setup.edit_as_colleague(row, Field.objects.get(name="X"), "filled in")

    setup.assert_refused("changed_since")
    setup.assert_refused("changed_since", setup.undo(skip=1))
    assert set(setup.table.field_set.values_list("name", flat=True)) == {
        "Name",
        "City",
        "X",
        "Y",
    }
    assert not Action.objects.filter(undone_at__isnull=False).exists()
    # The refused attempt didn't drop the change it was told to skip either.
    assert setup.undo(skip=2)["status"] == "nothing_to_undo"
    setup.edit_as_colleague(row, Field.objects.get(name="X"), "")
    assert Action.objects.filter(
        session=mcp_undo_session_id(setup.endpoint), type="create_rows"
    ).exists()


# -- somebody else worked on the same data -----------------------------------------


@pytest.mark.django_db
def test_an_undo_never_overwrites_a_newer_value(setup):
    row, other = setup.create("A", "B")
    setup.update(row, Name="assistant")
    setup.edit_as_colleague(row, setup.name, "colleague")

    setup.assert_refused("changed_since")
    assert setup.rows()[0][0] == "colleague"

    # Another cell of the same row is nobody's loss.
    setup.edit_as_colleague(row, setup.name, "assistant")
    setup.edit_as_colleague(row, setup.city, "Jeddah")
    assert setup.undo()["status"] == "undone"
    assert setup.rows() == [("A", "Jeddah"), ("B", None)]

    # A redo is held to the same rule.
    setup.edit_as_colleague(row, setup.name, "colleague")
    setup.assert_refused("changed_since", setup.redo())
    assert setup.rows()[0][0] == "colleague"


@pytest.mark.django_db
def test_created_rows_that_were_filled_in_stay(setup):
    (row,) = setup.create("A")
    setup.edit_as_colleague(row, setup.city, "Jeddah")
    setup.assert_refused("changed_since")

    setup.edit_as_colleague(row, setup.city, None)
    notes = FieldHandler().create_field(setup.user, setup.table, "text", name="Notes")
    setup.edit_as_colleague(row, notes, "a new column")
    setup.assert_refused("changed_since")
    assert len(setup.rows()) == 1


@pytest.mark.django_db
def test_rows_that_are_gone_are_not_recreated(setup):
    row, _ = setup.create("A", "B")
    setup.update(row, Name="A2")
    RowHandler().delete_rows(setup.colleague, setup.table, [row])
    setup.assert_refused("missing")
    assert setup.rows() == [("B", None)]


@pytest.mark.django_db
def test_a_change_can_be_kept_to_undo_the_one_before_it(setup):
    (first,) = setup.create("A")
    (second,) = setup.create("B")
    setup.edit_as_colleague(second, setup.city, "Jeddah")
    setup.assert_refused("changed_since")

    assert setup.undo(skip=1)["changes"][0]["row_ids"] == [first]
    assert setup.rows() == [("B", "Jeddah")]
    assert setup.undo()["status"] == "nothing_to_undo"
    assert setup.redo()["status"] == "redone"
    assert len(setup.rows()) == 2


# -- permissions --------------------------------------------------------------------


@pytest.mark.django_db
def test_undo_uses_the_permissions_of_today(setup):
    (row,) = setup.create("A")
    setup.update(row, Name="B")
    WorkspaceUser.objects.filter(user=setup.user, workspace=setup.workspace).update(
        permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    # A guest without a grant doesn't see the table at all.
    setup.assert_refused("missing")
    assert setup.rows() == [("B", None)]


@pytest.mark.django_db
def test_who_may_only_read_the_table_now_cannot_undo(setup):
    (row,) = setup.create("A")
    setup.update(row, Name="B")
    member = WorkspaceUser.objects.get(user=setup.user, workspace=setup.workspace)
    member.permissions = WORKSPACE_USER_PERMISSION_GUEST
    member.save()
    TableGrant.objects.create(
        workspace_user=member, table=setup.table, level=TableAccessLevel.VIEWER
    )
    setup.assert_refused("no_permission")
    assert setup.rows() == [("B", None)]


# -- protected fields ------------------------------------------------------------------


@pytest.mark.django_db
@database_vault
def test_changes_to_a_protected_table_say_that_they_cannot_be_undone(setup):
    setup.create("before")
    setup.protect(setup.city)

    result = call_raw(
        setup.endpoint,
        "create_rows",
        table_id=setup.table.id,
        rows=[{"Name": "A", "City": "canary"}],
    )
    assert len(result.content) == 2
    assert "can't take this change back" in result.content[1].text
    assert "protected" in result.content[1].text

    marker = Action.objects.get(type="mcp_change_without_undo")
    assert marker.params == {"tool": "create_rows", "reason": "protected"}
    # The older change isn't undone in its place.
    setup.assert_refused("protected")
    assert [name for name, _ in setup.rows()] == ["before", "A"]
    assert setup.undo(skip=1)["status"] == "undone"
    assert [name for name, _ in setup.rows()] == ["A"]


@pytest.mark.django_db
@database_vault
def test_an_old_value_is_not_put_back_into_a_field_that_is_protected_by_now(setup):
    (row,) = setup.create("A")
    setup.update(row, City="canary")
    setup.update(row, City="")
    setup.protect(setup.city)

    result = call_raw(setup.endpoint, "undo")
    assert json.loads(result.content[0].text)["reason"] == "protected"
    assert "canary" not in result.content[0].text
    assert setup.rows() == [("A", "")]


@pytest.mark.django_db
@database_vault
def test_deleting_rows_of_a_protected_table_is_undone_without_showing_them(setup):
    (row,) = setup.create("canary")
    setup.protect(setup.name)
    call(setup.endpoint, "delete_rows", table_id=setup.table.id, row_ids=[row])

    result = call_raw(setup.endpoint, "undo")
    assert json.loads(result.content[0].text)["status"] == "undone"
    assert "canary" not in result.content[0].text
    assert setup.rows() == [("canary", None)]


@pytest.mark.django_db
@database_vault
def test_a_protected_field_keeps_its_shape(setup):
    run(
        setup.endpoint,
        "create_fields",
        {"table_id": setup.table.id, "fields": [{"name": "X", "type": "text"}]},
    )
    field = Field.objects.get(name="X")
    run(setup.endpoint, "update_fields", {"fields": [{"id": field.id, "name": "Y"}]})
    setup.protect(field)

    setup.assert_refused("protected")
    setup.assert_refused("protected", setup.undo(skip=1))
    field.refresh_from_db()
    assert (field.name, field.trashed) == ("Y", False)


@pytest.mark.django_db
def test_undo_is_blocked_while_the_protection_is_unavailable(setup):
    setup.create("A")
    setup.protect(setup.city)
    FieldHandler().delete_field(setup.user, setup.city)

    result = call_raw(setup.endpoint, "undo")
    assert result.isError is True
    assert "PROTECTION_UNAVAILABLE" in result.content[0].text
    assert setup.table.get_model().objects.count() == 1


# -- fields, tables and databases --------------------------------------------------------


@pytest.mark.django_db
def test_field_changes_are_undone_with_their_data(setup):
    (row,) = setup.create("A")
    setup.update(row, City="12 street")
    run(
        setup.endpoint,
        "update_fields",
        {"fields": [{"id": setup.city.id, "name": "Number", "type": "number"}]},
    )
    setup.update(row, Number=5)

    assert setup.undo()["changes"][0]["change"] == "update_rows"
    # The assistant's own undone change of the row is no newer work.
    answer = setup.undo()
    assert answer["status"] == "undone", answer
    field = Field.objects.get(id=setup.city.id).specific
    assert (field.name, field.get_type().type) == ("City", "text")
    assert setup.rows() == [("A", "12 street")]

    assert setup.redo()["status"] == "redone"
    RowHandler().update_rows(
        setup.colleague, setup.table, [{"id": row, setup.city.db_column: 7}]
    )
    setup.assert_refused("changed_since")


@pytest.mark.django_db
def test_a_field_that_a_colleague_changed_stays(setup):
    run(
        setup.endpoint,
        "update_fields",
        {"fields": [{"id": setup.city.id, "name": "Town"}]},
    )
    UpdateFieldActionType.do(
        setup.colleague,
        FieldHandler().get_specific_field_for_update(setup.city.id),
        name="Place",
    )
    setup.assert_refused("changed_since")
    assert Field.objects.get(id=setup.city.id).name == "Place"


@pytest.mark.django_db
def test_a_field_with_a_default_can_be_undone(setup):
    setup.create("A")
    run(
        setup.endpoint,
        "create_fields",
        {
            "table_id": setup.table.id,
            "fields": [{"name": "X", "type": "text", "text_default": "new"}],
        },
    )
    assert setup.undo()["status"] == "undone"
    assert not Field.objects.filter(name="X").exists()
    assert setup.redo()["status"] == "redone"


@pytest.mark.django_db
def test_deleted_fields_and_tables_come_back(setup):
    run(setup.endpoint, "delete_fields", {"field_ids": [setup.city.id]})
    run(setup.endpoint, "delete_table", {"table_id": setup.table.id})
    assert setup.undo()["changes"][0]["change"] == "delete_table"
    assert setup.undo()["changes"][0]["change"] == "delete_field"
    assert Table.objects.filter(id=setup.table.id).exists()
    assert Field.objects.filter(id=setup.city.id).exists()
    assert setup.redo()["status"] == "redone"
    assert setup.redo()["status"] == "redone"
    assert not Table.objects.filter(id=setup.table.id).exists()


@pytest.mark.django_db
def test_a_new_table_that_is_in_use_stays(setup):
    call(setup.endpoint, "create_table", database_id=setup.database.id, name="Orders")
    table = Table.objects.get(name="Orders")
    (row,) = call(
        setup.endpoint,
        "create_rows",
        table_id=table.id,
        rows=[{table.field_set.get().name: "A"}],
    )
    assert setup.undo()["status"] == "undone"
    CreateRowsActionType.do(setup.colleague, table, [{}])
    setup.assert_refused("changed_since")
    assert Table.objects.filter(id=table.id).exists()


@pytest.mark.django_db
def test_a_renamed_table_and_a_new_database(setup):
    run(setup.endpoint, "create_database", {"name": "Shop"})
    run(setup.endpoint, "update_table", {"table_id": setup.table.id, "name": "People"})
    TableHandler().update_table_by_id(setup.colleague, setup.table.id, name="Staff")
    setup.assert_refused("changed_since")
    TableHandler().update_table_by_id(setup.colleague, setup.table.id, name="People")
    assert setup.undo()["status"] == "undone"
    assert Table.objects.get(id=setup.table.id).name == setup.table.name

    assert setup.undo()["changes"][0]["change"] == "create_application"
    assert setup.workspace.application_set.count() == 1
    assert setup.redo()["status"] == "redone"
    assert setup.workspace.application_set.count() == 2


# -- pages -----------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_page_is_undone_step_by_step(setup):
    created = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="Report",
        html=PAGE_V1,
    )
    view_id = created["view_id"]
    call(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V2, name="Two")
    call(setup.endpoint, "update_page_view", view_id=view_id, row_limit=7)

    def state():
        view = HtmlPageView.objects.get(id=view_id)
        return view.html, view.name, view.row_limit

    row_limit = HtmlPageView._meta.get_field("row_limit").default
    assert state() == (PAGE_V2, "Two", 7)
    assert setup.undo()["changes"][0]["change"] == "update_view"
    assert state() == (PAGE_V2, "Two", row_limit)
    assert setup.undo()["changes"] == [
        {
            "change": "update_mcp_page_view",
            "table_id": setup.table.id,
            "view_id": view_id,
        }
    ]
    assert state() == (PAGE_V1, "Report", row_limit)
    assert setup.redo()["status"] == "redone"
    assert state() == (PAGE_V2, "Two", row_limit)
    assert setup.undo()["status"] == "undone"
    assert [c["change"] for c in setup.undo()["changes"]] == [
        "update_mcp_page_view",
        "create_view",
    ]
    assert not HtmlPageView.objects.filter(id=view_id).exists()
    assert setup.redo()["status"] == "redone"
    assert state() == (PAGE_V1, "Report", row_limit)
    # The document isn't copied into the actions.
    assert "<h1>" not in json.dumps(list(Action.objects.values_list("params")))


@pytest.mark.django_db
def test_a_page_that_a_person_edited_stays(setup):
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="Report",
        html=PAGE_V1,
    )["view_id"]
    HtmlPageView.objects.filter(id=view_id).update(html="<p>by hand</p>")
    setup.assert_refused("changed_since")
    assert HtmlPageView.objects.get(id=view_id).html == "<p>by hand</p>"


@pytest.mark.django_db
def test_restoring_a_revision_can_be_undone_and_no_change_is_no_step(setup):
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="Report",
        html=PAGE_V1,
    )["view_id"]
    call(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V2)
    revision = page_services.list_page_revisions(setup.user, setup.workspace, view_id)[
        0
    ]
    call(
        setup.endpoint,
        "restore_page_view_revision",
        view_id=view_id,
        revision_id=revision["revision_id"],
    )
    result = call_raw(setup.endpoint, "update_page_view", view_id=view_id)
    assert len(result.content) == 1

    assert HtmlPageView.objects.get(id=view_id).html == PAGE_V1
    assert setup.undo()["status"] == "undone"
    assert HtmlPageView.objects.get(id=view_id).html == PAGE_V2


@pytest.mark.django_db
def test_only_asking_for_more_rights_does_not_undo_the_change_before_it(setup):
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="Report",
        html=PAGE_V1,
    )["view_id"]
    call(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V2)
    table = {"key": "items", "table_id": setup.table.id, "rights": ["read"]}
    app = {"tables": [table], "screens": []}
    result = call_raw(setup.endpoint, "update_page_view", view_id=view_id, app=app)
    assert "app_error" not in json.loads(result.content[0].text)
    assert "can't take this change back" in result.content[1].text

    setup.assert_refused("not_tracked")
    assert HtmlPageView.objects.get(id=view_id).html == PAGE_V2


@pytest.mark.django_db
def test_undo_stops_an_interactive_page_until_it_is_the_approved_one(setup):
    table = {"key": "items", "table_id": setup.table.id, "rights": ["read"]}
    app = {"tables": [table], "screens": []}
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="App",
        html=PAGE_V1,
        app=app,
    )["view_id"]
    call(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V2)
    view = HtmlPageView.objects.get(id=view_id)
    handler = PageAppHandler()
    shown = handler.describe(setup.user, view)["approval"]
    handler.approve(setup.user, view, shown["request_digest"])

    assert setup.undo()["status"] == "undone"
    view = HtmlPageView.objects.get(id=view_id)
    assert view.html == PAGE_V1
    approval = handler.describe(setup.user, view)["approval"]
    assert approval["status"] == "document_changed"

    assert setup.redo()["status"] == "redone"
    view = HtmlPageView.objects.get(id=view_id)
    assert view.html == PAGE_V2
    approval = handler.describe(setup.user, view)["approval"]
    assert approval["status"] == "approved"


@pytest.mark.django_db
def test_undo_and_redo_of_a_page_reach_open_windows(setup, view_updates):
    table = {"key": "items", "table_id": setup.table.id, "rights": ["read"]}
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="App",
        html=PAGE_V1,
        app={"tables": [table], "screens": []},
    )["view_id"]
    call(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V2)

    for replay, html in ((setup.undo, PAGE_V1), (setup.redo, PAGE_V2)):
        with view_updates() as sent:
            replay()
        view = HtmlPageView.objects.get(id=view_id)
        payload = sent[-1][1]["view"]
        assert payload["html"] == view.html == html
        assert payload["page_app"]["content_digest"] == view_digest(view)


@pytest.mark.django_db
@database_vault
def test_a_page_with_protected_data_is_left_to_the_person(setup):
    view_id = call(
        setup.endpoint,
        "create_page_view",
        table_id=setup.table.id,
        name="Report",
        html=PAGE_V1,
    )["view_id"]
    setup.protect(setup.city)

    result = call_raw(
        setup.endpoint,
        "update_page_view",
        view_id=view_id,
        html=PAGE_V2,
        protected_field_ids=[setup.city.id],
    )
    pending = json.loads(result.content[0].text)
    assert pending["status"] == "pending_approval"
    assert "decides about that page" in result.content[1].text
    setup.assert_refused("needs_approval")

    # Undoing the older change would replace what the person approved.
    approve_artifact_draft(user=setup.user, draft_id=pending["draft_id"])
    setup.assert_refused("needs_approval", setup.undo(skip=1))
    assert HtmlPageView.objects.get(id=view_id).html == PAGE_V2

    # Publishing over it revokes the approval, which an undo can't give back.
    view = HtmlPageView.objects.get(id=view_id)
    submit_mcp_page_change(
        user=setup.user,
        endpoint=setup.endpoint,
        view=view,
        html=PAGE_V2,
        protected_field_ids=[setup.city.id],
    )
    result = call_raw(setup.endpoint, "update_page_view", view_id=view_id, html=PAGE_V1)
    assert "decides about that page" in result.content[1].text


# -- the tools themselves ------------------------------------------------------------------


@pytest.mark.django_db
def test_a_tool_without_an_undoable_action_says_so(setup, monkeypatch):
    tool = mcp_tool_registry.get("delete_rows")
    monkeypatch.setattr(
        type(tool), "_sync_call", lambda self, endpoint, args: "Something happened."
    )
    result = call_raw(
        setup.endpoint, "delete_rows", table_id=setup.table.id, row_ids=[1]
    )
    assert result.content[0].text == "Something happened."
    assert "No undo information is kept" in result.content[1].text
    setup.assert_refused("not_tracked")


@pytest.mark.django_db
def test_an_action_nobody_checked_is_not_undone(setup):
    assert not is_undoable("delete_workspace")
    setup.create("A")
    Action.objects.filter(type="create_rows").update(type="import_rows")
    setup.assert_refused("not_tracked")


@pytest.mark.django_db
def test_an_unexpected_failure_changes_nothing_and_says_nothing(setup, monkeypatch):
    (row,) = setup.create("A")
    setup.update(row, Name="B")

    def fail(*args, **kwargs):
        raise RuntimeError("canary")

    monkeypatch.setattr(UpdateRowsActionType, "undo", fail)
    result = call_raw(setup.endpoint, "undo")
    assert "canary" not in result.content[0].text
    assert json.loads(result.content[0].text)["reason"] == "failed"
    monkeypatch.undo()
    assert setup.undo()["status"] == "undone"


@pytest.mark.django_db
def test_the_call_leaves_the_users_own_session_alone(setup):
    user = setup.endpoint.user
    set_untrusted_client_session_id(user, "browser-tab")
    with pytest.raises(RuntimeError):
        with mcp_undo_session(setup.endpoint, "group"):
            assert user.untrusted_client_session_id == f"mcp-{setup.endpoint.id}"
            raise RuntimeError
    assert user.untrusted_client_session_id == "browser-tab"
    assert database_services.list_tables(user, setup.workspace)


def test_undo_belongs_to_no_reading_tool_and_every_change_names_its_tool():
    for name in REPLAY_TOOLS:
        tool = mcp_tool_registry.get(name)
        assert (tool.enabled, tool.group, tool.read_only, tool.destructive) == (
            True,
            GROUP_UNDO,
            False,
            True,
        )
    assert set(_TOOLS) == set(_GUARDS)
    # A new tool that changes something has to be thought about here.
    assert set().union(*_TOOLS.values()) == {
        tool.type
        for tool in mcp_tool_registry.get_all()
        if not tool.read_only and tool.type not in REPLAY_TOOLS
    }


# -- what a connection may do ---------------------------------------------------------


@pytest.mark.django_db
def test_a_connection_by_sign_in_has_its_own_undo(setup):
    tools = ["create_rows", "undo", "redo"]
    connection = setup.create_endpoint(
        key=None, oauth_client_id="app-1", allowed_tools=tools
    )
    other = setup.create_endpoint(
        key=None, oauth_client_id="app-2", allowed_tools=tools
    )
    setup.create("key")
    setup.create("signed in", endpoint=connection)

    assert setup.undo(other)["status"] == "nothing_to_undo"
    assert setup.undo(connection)["status"] == "undone"
    assert setup.undo(connection)["status"] == "nothing_to_undo"
    assert [name for name, _ in setup.rows()] == ["key"]


@pytest.mark.django_db
def test_a_connection_that_may_only_read_cannot_undo_or_redo(setup):
    connection = setup.create_endpoint(
        key=None,
        oauth_client_id="app-1",
        allowed_tools=["create_rows", "list_table_rows", "undo", "redo"],
    )
    setup.create("A", endpoint=connection)
    connection.allowed_tools = ["list_table_rows"]
    connection.save()
    for tool in ("undo", "redo"):
        assert call_raw(connection, tool).isError is True

    # Even with `undo` left on by itself it changes nothing.
    connection.allowed_tools = ["list_table_rows", "undo", "redo"]
    connection.save()
    setup.assert_refused("tool_not_allowed", setup.undo(connection))
    assert len(setup.rows()) == 1


# -- the same changes in Jadawel itself --------------------------------------------------


class Api:
    def __init__(self, api_client, data_fixture, endpoint):
        self.client = api_client
        self.token = data_fixture.generate_token(endpoint.user)
        self.url = reverse(
            "api:arabase:mcp_endpoint_changes", kwargs={"endpoint_id": endpoint.id}
        )

    def get(self, token=None):
        return self.client.get(
            self.url, HTTP_AUTHORIZATION=f"JWT {token or self.token}"
        )

    def post(self, change_id, command, token=None):
        return self.client.post(
            self.url,
            {"change_id": change_id, "command": command},
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token or self.token}",
        )


@pytest.mark.django_db
def test_a_person_sees_and_undoes_what_the_assistant_did(
    setup, api_client, data_fixture
):
    api = Api(api_client, data_fixture, setup.endpoint)
    assert api.get().json() == {"changes": []}
    (first,) = setup.create("canary")
    setup.create("B")
    # The person can still take back what the assistant may not do any more.
    MCPEndpoint.objects.filter(id=setup.endpoint.id).update(allowed_tools=[])

    response = api.get()
    assert "canary" not in response.content.decode()
    newest, oldest = response.json()["changes"]
    assert (oldest["can_undo"], oldest["can_redo"], oldest["undone"]) == (
        True,
        False,
        False,
    )
    assert oldest["actions"] == [
        {
            "change": "create_rows",
            "table_id": setup.table.id,
            "table_name": setup.table.name,
            "row_count": 1,
            "row_ids": [first],
        }
    ]

    # Any of them, as long as nothing builds on it.
    answer = api.post(oldest["id"], "undo").json()
    assert answer["status"] == "undone"
    assert [(c["can_undo"], c["can_redo"]) for c in answer["changes"]] == [
        (True, False),
        (False, True),
    ]
    assert [name for name, _ in setup.rows()] == ["B"]
    assert api.post(newest["id"], "redo").json()["status"] == "nothing_to_redo"
    assert api.post(oldest["id"], "redo").json()["status"] == "redone"

    setup.edit_as_colleague(first, setup.city, "Jeddah")
    answer = api.post(oldest["id"], "undo").json()
    assert (answer["status"], answer["reason"]) == ("refused", "changed_since")
    assert len(setup.rows()) == 2


@pytest.mark.django_db
def test_nobody_else_reaches_the_changes_of_a_connection(
    setup, api_client, data_fixture
):
    api = Api(api_client, data_fixture, setup.endpoint)
    setup.create("A")
    change_id = api.get().json()["changes"][0]["id"]
    # An administrator of the same workspace.
    token = data_fixture.generate_token(setup.colleague)
    assert api.get(token).status_code == 404
    assert api.post(change_id, "undo", token).status_code == 404

    # Nor another connection of the same person.
    other = Api(api_client, data_fixture, setup.create_endpoint())
    assert other.get().json() == {"changes": []}
    assert other.post(change_id, "undo").json()["status"] == "nothing_to_undo"
    assert len(setup.rows()) == 1


# -- newer work that the assistant's own undo must not hide ---------------------------


def convert_city_to_number(setup):
    run(
        setup.endpoint,
        "update_fields",
        {"fields": [{"id": setup.city.id, "type": "number"}]},
    )


def edit_in_browser(setup, row_id, field, value):
    UpdateRowsActionType.do(
        setup.colleague, setup.table, [{"id": row_id, field.db_column: value}]
    )
    local_cache.clear()


def cells(setup, field):
    return list(setup.table.get_model().objects.values_list(field.db_column, flat=True))


@pytest.mark.django_db
def test_undoing_a_row_change_does_not_hide_a_colleagues_edit(setup):
    (row,) = setup.create("A")
    setup.update(row, City="12")
    convert_city_to_number(setup)
    setup.update(row, Name="B")
    edit_in_browser(setup, row, setup.city, 99)

    assert setup.undo()["changes"][0]["change"] == "update_rows"
    setup.assert_refused("changed_since")
    assert cells(setup, setup.city) == [99]


@pytest.mark.django_db
def test_undoing_a_row_change_does_not_hide_a_protected_assistants_edit(setup):
    (row,) = setup.create("A")
    convert_city_to_number(setup)
    setup.update(row, Name="B")
    other = setup.create_endpoint()
    setup.protect(setup.name, other)
    call(
        other,
        "update_rows",
        table_id=setup.table.id,
        rows=[{"id": row, "City": 99}],
    )

    assert setup.undo()["changes"][0]["change"] == "update_rows"
    setup.assert_refused("changed_since")
    assert cells(setup, setup.city) == [99]


@pytest.mark.django_db
def test_a_new_table_with_a_hidden_colleagues_edit_stays(setup):
    call(
        setup.endpoint,
        "create_table",
        database_id=setup.database.id,
        name="Orders",
        fields=[{"name": "Note", "type": "text"}],
    )
    table = Table.objects.get(name="Orders")
    primary = table.field_set.get(primary=True)
    note = table.field_set.get(name="Note")
    # A row that was there right after the call, as a template would leave it.
    row = table.get_model().objects.create()
    table.get_model().objects.update(updated_on=table.created_on)
    call(
        setup.endpoint,
        "update_rows",
        table_id=table.id,
        rows=[{"id": row.id, primary.name: "B"}],
    )
    UpdateRowsActionType.do(
        setup.colleague, table, [{"id": row.id, note.db_column: "mine"}]
    )

    assert setup.undo()["changes"][0]["change"] == "update_rows"
    setup.assert_refused("changed_since")
    assert Table.objects.filter(id=table.id).exists()


@pytest.mark.django_db
def test_row_and_field_changes_go_back_and_forth_together(setup):
    (row,) = setup.create("A")
    setup.update(row, City="12")
    convert_city_to_number(setup)
    setup.update(row, City=5)
    for _ in range(2):
        for _ in range(3):
            answer = setup.undo()
            assert answer["status"] == "undone", answer
        assert setup.rows() == [("A", None)]
        for _ in range(3):
            answer = setup.redo()
            assert answer["status"] == "redone", answer
        assert cells(setup, setup.city) == [5]


@pytest.mark.django_db
def test_a_field_deletion_is_not_redone_over_newer_data(setup):
    (row,) = setup.create("A")
    run(setup.endpoint, "delete_fields", {"field_ids": [setup.city.id]})
    assert setup.undo()["status"] == "undone"
    assert setup.redo()["status"] == "redone"
    assert setup.undo()["status"] == "undone"

    edit_in_browser(setup, row, setup.city, "Jeddah")
    setup.assert_refused("changed_since", setup.redo())
    assert setup.rows() == [("A", "Jeddah")]


@pytest.mark.django_db
def test_a_field_deletion_is_not_redone_after_the_field_was_changed(setup):
    run(setup.endpoint, "delete_fields", {"field_ids": [setup.city.id]})
    assert setup.undo()["status"] == "undone"
    UpdateFieldActionType.do(
        setup.colleague,
        FieldHandler().get_specific_field_for_update(setup.city.id),
        name="Place",
    )
    setup.assert_refused("changed_since", setup.redo())
    assert Field.objects.filter(id=setup.city.id).exists()


@pytest.mark.django_db
def test_an_undo_in_the_browser_counts_as_a_newer_change(setup):
    set_untrusted_client_session_id(setup.colleague, "tab")
    UpdateFieldActionType.do(
        setup.colleague,
        FieldHandler().get_specific_field_for_update(setup.city.id),
        name="Place",
    )
    run(
        setup.endpoint,
        "update_fields",
        {"fields": [{"id": setup.city.id, "name": "Town"}]},
    )
    action = Action.objects.get(session="tab")
    (undone,) = ActionHandler.undo(setup.colleague, [action.scope], "tab")
    assert undone.error is None
    assert Field.objects.get(id=setup.city.id).name == "City"

    setup.assert_refused("changed_since")
    assert Field.objects.get(id=setup.city.id).name == "City"


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["update_field", "create_field"])
def test_nobody_can_write_between_the_comparison_and_the_undo(setup, change):
    if change == "update_field":
        convert_city_to_number(setup)
    else:
        run(
            setup.endpoint,
            "create_fields",
            {"table_id": setup.table.id, "fields": [{"name": "X", "type": "text"}]},
        )
    action = Action.objects.get(type=change)
    replay = Replay(
        setup.endpoint, get_mcp_protection_policy_state(setup.endpoint), action, False
    )
    # The change itself locked the table for the rest of this test's transaction, so
    # look at the statements instead of the lock.
    with CaptureQueriesContext(connection) as queries:
        check_replay(replay)
    statements = [query["sql"] for query in queries]
    lock = next(i for i, sql in enumerate(statements) if "LOCK TABLE" in sql)
    name = setup.table.get_database_table_name()
    assert name in statements[lock]
    compared = [i for i, sql in enumerate(statements) if f'FROM "{name}"' in sql]
    assert compared and lock < min(compared)


@pytest.mark.django_db(transaction=True)
def test_an_edit_that_is_being_saved_makes_the_undo_wait_or_give_up(setup, monkeypatch):
    monkeypatch.setattr(guards, "_LOCK_TIMEOUT", "200ms")
    (row,) = setup.create("A")
    convert_city_to_number(setup)
    written, finish = Event(), Event()

    def edit_slowly():
        try:
            with transaction.atomic():
                edit_in_browser(setup, row, setup.city, 99)
                written.set()
                finish.wait(20)
        finally:
            written.set()
            connection.close()

    thread = Thread(target=edit_slowly)
    thread.start()
    try:
        assert written.wait(20)
        setup.assert_refused("busy")
    finally:
        finish.set()
        thread.join()
    setup.assert_refused("changed_since")
    assert cells(setup, setup.city) == [99]


# -- what the person decided ------------------------------------------------------------


@pytest.mark.django_db
def test_an_older_field_change_stays_under_a_newer_one(setup, api_client, data_fixture):
    api = Api(api_client, data_fixture, setup.endpoint)
    for name in ("Town", "Place"):
        run(
            setup.endpoint,
            "update_fields",
            {"fields": [{"id": setup.city.id, "name": name}]},
        )
    newest, oldest = api.get().json()["changes"]
    answer = api.post(oldest["id"], "undo").json()
    assert (answer["status"], answer.get("reason")) == ("refused", "changed_since")
    assert Field.objects.get(id=setup.city.id).name == "Place"

    assert api.post(newest["id"], "undo").json()["status"] == "undone"
    assert api.post(oldest["id"], "undo").json()["status"] == "undone"
    assert Field.objects.get(id=setup.city.id).name == "City"
    assert api.post(oldest["id"], "redo").json()["status"] == "redone"
    assert api.post(newest["id"], "redo").json()["status"] == "redone"
    assert Field.objects.get(id=setup.city.id).name == "Place"


@pytest.mark.django_db
def test_an_assistant_cannot_redo_what_the_person_undid(
    setup, api_client, data_fixture
):
    api = Api(api_client, data_fixture, setup.endpoint)
    setup.create("A")
    change_id = api.get().json()["changes"][0]["id"]
    assert api.post(change_id, "undo").json()["status"] == "undone"

    assert setup.redo()["status"] == "nothing_to_redo"
    assert setup.rows() == []

    # The person can, and then it is a change of the assistant again.
    (change,) = api.get().json()["changes"]
    assert (change["undone"], change["can_redo"]) == (True, True)
    assert api.post(change_id, "redo").json()["status"] == "redone"
    assert setup.undo()["status"] == "undone"
    assert setup.redo()["status"] == "redone"


@pytest.mark.django_db
def test_the_person_still_sees_a_change_that_undo_skipped(
    setup, api_client, data_fixture
):
    api = Api(api_client, data_fixture, setup.endpoint)
    setup.create("A")
    setup.create("B")
    assert setup.undo(skip=1)["status"] == "undone"
    assert setup.undo()["status"] == "nothing_to_undo"

    skipped, undone = api.get().json()["changes"]
    assert (skipped["undone"], skipped["can_undo"]) == (False, True)
    assert undone["undone"] is True
    assert api.post(skipped["id"], "undo").json()["status"] == "undone"
    assert setup.rows() == []

    # Neither the person's undo nor their redo gives it back to the assistant.
    assert api.post(skipped["id"], "redo").json()["status"] == "redone"
    assert setup.undo()["status"] == "nothing_to_undo"
    assert [name for name, _ in setup.rows()] == ["B"]


# -- deleted rows of a protected table -----------------------------------------------------


@pytest.mark.django_db
@database_vault
def test_deleting_protected_rows_keeps_no_values_in_the_undo_history(setup):
    (row,) = setup.create("canary-name")
    setup.edit_as_colleague(row, setup.city, "canary-city")
    setup.protect(setup.city)
    call(setup.endpoint, "delete_rows", table_id=setup.table.id, row_ids=[row])

    action = Action.objects.get(type="delete_rows")
    assert "canary" not in json.dumps(action.params)
    # The history still tells that the row was deleted.
    assert RowHistory.objects.filter(row_id=row, action_type="delete_rows").exists()

    assert setup.undo()["status"] == "undone"
    assert setup.rows() == [("canary-name", "canary-city")]
    assert setup.redo()["status"] == "redone"
    assert setup.rows() == []
    assert setup.undo()["status"] == "undone"
    assert "canary" not in json.dumps(Action.objects.get(id=action.id).params)

    edit_in_browser(setup, row, setup.name, "newer")
    setup.assert_refused("changed_since", setup.redo())
    assert setup.rows() == [("newer", "canary-city")]
