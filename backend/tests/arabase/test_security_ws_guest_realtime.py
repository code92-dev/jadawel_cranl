"""What a table guest's open socket receives (docs/TABLE_LEVEL_ACCESS_PLAN.md).

A guest may listen to a granted table, but the table page carries complete rows and
fields. Anything that reads out of a table they were never granted must be left out,
exactly as the REST API leaves it out, and the events must stop when the access does.
"""

import json
from datetime import datetime, timezone

from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

import pytest
from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.handler import TableAccessHandler
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.config.asgi import application
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.models import RowHistory
from jadawel.contrib.database.rows.signals import rows_history_updated
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.cache import local_cache
from jadawel.core.handler import CoreHandler

SECRET = "zzsecret"

pytestmark = pytest.mark.enable_signals(
    "jadawel.ws.tasks.broadcast_to_channel_group.delay",
    "jadawel.ws.tasks.broadcast_to_users.delay",
    "jadawel.ws.tasks.broadcast_to_permitted_users.delay",
)


@pytest.fixture(autouse=True)
def allow_async_unsafe(monkeypatch, async_event_loop):
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


class Setup:
    """A granted table whose link and formula read out of a secret table."""

    def __init__(self, data_fixture, level=TableAccessLevel.VIEWER):
        self.admin, self.admin_token = data_fixture.create_user_and_token()
        self.workspace = data_fixture.create_workspace(user=self.admin)
        database = data_fixture.create_database_application(workspace=self.workspace)
        self.database = database
        self.table = data_fixture.create_database_table(database=database)
        self.secret_table = data_fixture.create_database_table(
            database=database, name="Salaries"
        )
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        self.secret_name = data_fixture.create_text_field(
            table=self.secret_table, name="Name", primary=True
        )
        self.link = FieldHandler().create_field(
            self.admin,
            self.table,
            "link_row",
            name="Link",
            link_row_table=self.secret_table,
        )
        self.formula = FieldHandler().create_field(
            self.admin,
            self.table,
            "formula",
            name="Formula",
            formula="join(lookup('Link', 'Name'), ',')",
        )
        self.secret_row = RowHandler().create_row(
            self.admin, self.secret_table, {f"field_{self.secret_name.id}": SECRET}
        )
        self.row = RowHandler().create_row(self.admin, self.table, self.values("first"))
        self.view = data_fixture.create_grid_view(table=self.table)
        self.guest, self.token = data_fixture.create_user_and_token()
        self.workspace_user = data_fixture.create_user_workspace(
            workspace=self.workspace,
            user=self.guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        )
        TableGrant.objects.create(
            workspace_user=self.workspace_user, table=self.table, level=level
        )

    def values(self, name):
        return {
            f"field_{self.name.id}": name,
            f"field_{self.link.id}": [self.secret_row.id],
        }

    def leaks(self, message):
        text = json.dumps(message)
        return any(
            token in text
            for token in (
                SECRET,
                f"field_{self.link.id}",
                f"field_{self.formula.id}",
            )
        )


async def connect(token, *pages):
    communicator = WebsocketCommunicator(
        application,
        f"ws/core/?jwt_token={token}",
        headers=[(b"origin", b"http://localhost")],
    )
    await communicator.connect()
    await communicator.receive_json_from(timeout=5)
    for page in pages:
        await communicator.send_json_to(page)
        assert (await communicator.receive_json_from(timeout=5))["type"] == "page_add"
    return communicator


async def drain(communicator):
    """Everything the socket receives until it goes quiet."""

    messages = []
    while not await communicator.receive_nothing(timeout=0.5):
        messages.append(await communicator.receive_json_from())
    return messages


def run(function):
    """Runs sync code the way a request does, with its own request cache."""

    def wrapped(*args, **kwargs):
        with local_cache.context(), transaction.atomic():
            return function(*args, **kwargs)

    return sync_to_async(wrapped)


def by_type(messages):
    return {message["type"]: message for message in messages}


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_guest_row_events_leave_hidden_fields_out(data_fixture):
    setup = await run(Setup)(data_fixture)
    page = {"page": "table", "table_id": setup.table.id}
    guest = await connect(setup.token, page)
    member = await connect(setup.admin_token, page)

    def change_rows():
        row = RowHandler().create_row(setup.admin, setup.table, setup.values("new"))
        RowHandler().update_rows(
            setup.admin, setup.table, [{"id": row.id, **setup.values("changed")}]
        )
        RowHandler().delete_row_by_id(setup.admin, setup.table, row.id)

    await run(change_rows)()
    guest_events = by_type(await drain(guest))
    member_events = by_type(await drain(member))

    row_events = {"rows_created", "rows_updated", "rows_deleted"}
    assert row_events <= set(guest_events)
    assert not setup.leaks(guest_events)
    name = f"field_{setup.name.id}"
    assert guest_events["rows_created"]["rows"][0][name] == "new"
    updated = guest_events["rows_updated"]
    assert updated["rows_before_update"][0][name] == "new"
    assert updated["rows"][0][name] == "changed"
    assert updated["updated_field_ids"] == [setup.name.id]

    # A member keeps the complete payloads.
    assert row_events <= set(member_events)
    for event in row_events:
        row = member_events[event]["rows"][0]
        assert row[f"field_{setup.link.id}"][0]["value"] == SECRET
        assert row[f"field_{setup.formula.id}"] == SECRET
    assert set(member_events["rows_updated"]["updated_field_ids"]) >= {
        setup.name.id,
        setup.link.id,
    }

    await guest.disconnect()
    await member.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_guest_row_events_do_not_query_the_database(data_fixture):
    setup = await run(Setup)(data_fixture)
    page = {"page": "table", "table_id": setup.table.id}
    guest = await connect(setup.token, page)

    payload = {
        "type": "rows_created",
        "table_id": setup.table.id,
        "rows": [{"id": 1, "order": "1", f"field_{setup.link.id}": SECRET}],
        "metadata": {},
        "before_row_id": None,
    }

    from jadawel.ws.registries import page_registry

    with CaptureQueriesContext(connection) as captured:
        for _ in range(5):
            await sync_to_async(page_registry.get("table").broadcast)(
                payload, None, table_id=setup.table.id
            )
        messages = await drain(guest)

    assert len(messages) == 5
    assert not setup.leaks(messages)
    assert len(captured) == 0
    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_guest_field_events_leave_hidden_fields_out(data_fixture):
    setup = await run(Setup)(data_fixture)
    guest = await connect(setup.token, {"page": "table", "table_id": setup.table.id})
    handler = FieldHandler()

    def create_hidden():
        return handler.create_field(
            setup.admin,
            setup.table,
            "formula",
            name="Hidden formula",
            formula="concat(field('Formula'), 'x')",
        )

    def create_visible():
        return handler.create_field(
            setup.admin, setup.table, "text", name="Visible text"
        )

    hidden = await run(create_hidden)()
    assert await drain(guest) == []

    visible = await run(create_visible)()
    events = by_type(await drain(guest))
    assert events["field_created"]["field"]["id"] == visible.id

    # The socket follows: the new visible field is in the next row event, the new
    # hidden one is not.
    await run(RowHandler().create_row)(
        setup.admin, setup.table, {**setup.values("new"), f"field_{visible.id}": "ok"}
    )
    row = by_type(await drain(guest))["rows_created"]["rows"][0]
    assert row[f"field_{visible.id}"] == "ok"
    assert f"field_{hidden.id}" not in row
    assert not setup.leaks(row)

    # Renaming a visible field recalculates the hidden ones, a visible field that
    # starts reading out of the grant goes away.
    def make_it_hidden():
        handler.update_field(
            setup.admin,
            visible.specific,
            new_type_name="formula",
            formula="field('Formula')",
        )

    await run(make_it_hidden)()
    events = await drain(guest)
    assert not setup.leaks(events)
    assert "Hidden formula" not in json.dumps(events)
    assert by_type(events)["field_deleted"]["field_id"] == visible.id
    assert "field_updated" not in by_type(events)

    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("last"))
    row = by_type(await drain(guest))["rows_created"]["rows"][0]
    assert f"field_{visible.id}" not in row

    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_guest_view_events_leave_hidden_fields_out(data_fixture):
    setup = await run(Setup)(data_fixture)
    guest = await connect(setup.token, {"page": "table", "table_id": setup.table.id})
    handler = ViewHandler()

    def change_view():
        view_filter = handler.create_filter(
            setup.admin, setup.view, setup.formula, "contains", SECRET
        )
        handler.update_filter(setup.admin, view_filter, value=f"{SECRET}2")
        handler.create_filter(
            setup.admin, setup.view, setup.name, "contains", "visible"
        )
        handler.create_sort(setup.admin, setup.view, setup.formula, "ASC")
        handler.update_field_options(
            setup.view,
            {setup.name.id: {"width": 321}, setup.formula.id: {"width": 322}},
            user=setup.admin,
        )
        handler.duplicate_view(setup.admin, setup.view)

    await run(change_view)()
    messages = await drain(guest)
    assert SECRET not in json.dumps(messages)

    created = [m for m in messages if m["type"] == "view_filter_created"]
    assert [m["view_filter"]["value"] for m in created] == ["visible"]
    assert [m for m in messages if m["type"] == "view_sort_created"] == []
    # The rows did change, so the guest is told to fetch them again.
    assert {"type": "force_view_rows_refresh", "view_id": setup.view.id} in messages

    options = by_type(messages)["view_field_options_updated"]["field_options"]
    assert {int(key) for key in options} == {setup.name.id}

    duplicate = by_type(messages)["view_created"]["view"]
    assert [f["value"] for f in duplicate["filters"]] == ["visible"]
    assert duplicate["sortings"] == []

    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
@pytest.mark.parametrize("level", [TableAccessLevel.VIEWER, TableAccessLevel.EDITOR])
async def test_guest_row_history_events(data_fixture, level):
    setup = await run(Setup)(data_fixture, level=level)
    page = {"page": "row", "table_id": setup.table.id, "row_id": setup.row.id}
    guest = await connect(setup.token, page)
    member = await connect(setup.admin_token, page)

    def change_row():
        entry = RowHistory.objects.create(
            user_id=setup.admin.id,
            user_name="Admin",
            action_uuid="1",
            action_type="update_row",
            action_timestamp=datetime.now(tz=timezone.utc),
            table=setup.table,
            row_id=setup.row.id,
            field_names=[f"field_{setup.name.id}", f"field_{setup.formula.id}"],
            before_values={
                f"field_{setup.name.id}": "old",
                f"field_{setup.formula.id}": SECRET,
            },
            after_values={
                f"field_{setup.name.id}": "new",
                f"field_{setup.formula.id}": f"{SECRET}2",
            },
            fields_metadata={
                f"field_{setup.name.id}": {"type": "text"},
                f"field_{setup.formula.id}": {"type": "formula", "x": SECRET},
            },
        )
        rows_history_updated.send(
            None, table_id=setup.table.id, row_history_entries=[entry]
        )

    await run(change_row)()
    guest_messages = await drain(guest)
    assert not setup.leaks(guest_messages)
    if level == TableAccessLevel.EDITOR:
        entry = by_type(guest_messages)["row_history_updated"]["row_history_entry"]
        assert entry["after"] == {f"field_{setup.name.id}": "new"}
        assert entry["fields_metadata"] == {f"field_{setup.name.id}": {"type": "text"}}
    else:
        # Reading the history is not part of what a viewer guest may do.
        assert guest_messages == []

    member_messages = await drain(member)
    entry = by_type(member_messages)["row_history_updated"]["row_history_entry"]
    assert entry["before"][f"field_{setup.formula.id}"] == SECRET
    await guest.disconnect()
    await member.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_an_open_socket_follows_a_change_of_the_grants(data_fixture):
    setup = await run(Setup)(data_fixture)
    guest = await connect(setup.token, {"page": "table", "table_id": setup.table.id})

    def grant(*tables):
        TableAccessHandler().set_grants(
            setup.admin,
            setup.workspace,
            setup.workspace_user,
            [{"table_id": table.id, "level": "VIEWER"} for table in tables],
        )

    # More access: the linked table is granted too, so its values may be seen.
    await run(grant)(setup.table, setup.secret_table)
    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("a"))
    row = by_type(await drain(guest))["rows_created"]["rows"][0]
    assert row[f"field_{setup.formula.id}"] == SECRET

    # Less access.
    await run(grant)(setup.table)
    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("b"))
    events = await drain(guest)
    assert "rows_created" in by_type(events)
    assert not setup.leaks(events)

    # No access to this table.
    await run(grant)(setup.secret_table)
    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("c"))
    events = by_type(await drain(guest))
    assert "page_discard" in events
    assert "rows_created" not in events

    # And it can't subscribe again on the same connection.
    await guest.send_json_to({"page": "table", "table_id": setup.table.id})
    assert await drain(guest) == []
    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_an_open_socket_follows_a_member_who_becomes_a_guest(data_fixture):
    setup = await run(Setup)(data_fixture)
    member, token = await sync_to_async(data_fixture.create_user_and_token)()
    workspace_user = await sync_to_async(data_fixture.create_user_workspace)(
        workspace=setup.workspace, user=member, permissions="MEMBER"
    )
    socket = await connect(token, {"page": "table", "table_id": setup.table.id})

    await run(CoreHandler().update_workspace_user)(
        setup.admin, workspace_user, permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("a"))
    events = by_type(await drain(socket))
    assert "page_discard" in events
    assert "rows_created" not in events
    await socket.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_a_removed_guest_receives_nothing_more(data_fixture):
    setup = await run(Setup)(data_fixture)
    guest = await connect(setup.token, {"page": "table", "table_id": setup.table.id})

    await run(TableAccessHandler().revoke_guest)(
        setup.admin, setup.workspace, setup.workspace_user
    )
    await run(RowHandler().create_row)(setup.admin, setup.table, setup.values("a"))
    events = by_type(await drain(guest))
    assert "page_discard" in events
    assert "rows_created" not in events
    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_queued_events_are_not_sent_raw_after_leaving_the_page(data_fixture):
    """Leaving a page must not lift the restriction from what is still queued."""

    from jadawel.ws.registries import page_registry

    setup = await run(Setup)(data_fixture)
    page_type = page_registry.get("table")
    guest = await connect(setup.token, {"page": "table", "table_id": setup.table.id})
    payload = {
        "type": "rows_created",
        "table_id": setup.table.id,
        "rows": [{"id": 1, "order": "1", f"field_{setup.link.id}": SECRET}],
        "metadata": {},
        "before_row_id": None,
    }

    await guest.send_json_to({"remove_page": "table", "table_id": setup.table.id})
    await sync_to_async(page_type.broadcast)(payload, None, table_id=setup.table.id)
    assert not setup.leaks(await drain(guest))
    await guest.disconnect()


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
async def test_database_updates_do_not_name_ungranted_tables(data_fixture):
    setup = await run(Setup)(data_fixture)
    guest = await connect(setup.token)
    member = await connect(setup.admin_token)

    await run(CoreHandler().update_application)(
        setup.admin, setup.database, name="Renamed"
    )
    for socket in (guest, member):
        event = by_type(await drain(socket))["application_updated"]
        assert event["application"]["name"] == "Renamed"
        assert "Salaries" not in json.dumps(event)
        await socket.disconnect()
