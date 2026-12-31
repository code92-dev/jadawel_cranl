"""The history of a row has the changes made through its edit row link."""

from unittest.mock import patch

from django.shortcuts import reverse

import pytest

from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.utils.row_edit import generate_row_edit_token
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.models import RowHistory

pytestmark = pytest.mark.django_db


class World:
    def __init__(self, data_fixture, api_client):
        self.fixture, self.client = data_fixture, api_client
        self.user, self.token = data_fixture.create_user_and_token(first_name="Sara")
        self.table = data_fixture.create_database_table(user=self.user)
        self.other = data_fixture.create_database_table(
            user=self.user, database=self.table.database
        )
        self.name = data_fixture.create_text_field(table=self.table, primary=True)
        self.secret = data_fixture.create_text_field(table=self.table)
        primary = data_fixture.create_text_field(table=self.other, primary=True)
        create = FieldHandler().create_field
        self.age = create(self.user, self.table, "number", name="Age")
        self.due = create(self.user, self.table, "date", name="Due")
        self.password = create(self.user, self.table, "password", name="Password")
        self.client_field = create(
            self.user, self.table, "link_row", name="Client", link_row_table=self.other
        )
        self.form = data_fixture.create_form_view(table=self.table, public=True)
        for field in [self.name, self.age, self.due, self.password, self.client_field]:
            data_fixture.create_form_view_field_option(
                self.form, field, enabled=True, required=False
            )
        link = create(
            self.user,
            self.table,
            "form_view_edit_row",
            name="Link",
            form_view_id=self.form.id,
        )
        rows = RowHandler().create_rows
        [self.linked] = rows(
            self.user, self.other, [{primary.db_column: "Alula"}]
        ).created_rows
        [self.row] = rows(
            self.user,
            self.table,
            [{self.name.db_column: "Before", self.age.db_column: 1}],
        ).created_rows
        model = self.table.get_model()
        cell = getattr(model.objects.get(id=self.row.id), link.db_column)
        self.edit_token = generate_row_edit_token(self.form.slug, link.id, str(cell))
        assert not RowHistory.objects.exists()

    def edit(self, values, token=None):
        headers = {"HTTP_AUTHORIZATION": f"JWT {token}"} if token else {}
        response = self.client.patch(
            reverse(
                "api:database:views:form:edit_row",
                kwargs={"slug": self.form.slug, "row_token": self.edit_token},
            ),
            values,
            format="json",
            **headers,
        )
        assert response.status_code == 200, response.json()

    def history(self, table=None, row=None):
        table, row = table or self.table, row or self.row
        response = self.client.get(
            reverse(
                "api:database:rows:history",
                kwargs={"table_id": table.id, "row_id": row.id},
            ),
            HTTP_AUTHORIZATION=f"JWT {self.token}",
        )
        assert response.status_code == 200
        return response.json()["results"]


@pytest.fixture
def world(data_fixture, api_client):
    return World(data_fixture, api_client)


def test_a_visitor_is_not_named(world):
    name, age, due = (f.db_column for f in (world.name, world.age, world.due))
    values = {
        name: "After",
        age: "2",
        due: "2026-01-31",
        world.secret.db_column: "not in the form",
    }

    world.edit(values)

    [entry] = world.history()
    assert entry["user"] == {"id": None, "name": "Anonymous"}
    assert (entry["action_type"], entry["action_command_type"]) == ("update_rows", "DO")
    assert entry["before"] == {name: "Before", age: "1", due: None}
    assert entry["after"] == {name: "After", age: "2", due: "2026-01-31"}
    assert set(entry["fields_metadata"]) >= {name, age, due}
    assert world.secret.db_column not in entry["fields_metadata"]

    world.edit({name: "Again"})
    world.edit({name: "Again"})

    assert [e["after"].get(name) for e in world.history()] == ["Again", "After"]


def test_only_a_member_is_named(world):
    name = world.name.db_column
    _, stranger_token = world.fixture.create_user_and_token(first_name="Stranger")

    world.edit({name: "A"}, world.token)
    world.edit({name: "B"}, stranger_token)

    assert [entry["user"] for entry in world.history()] == [
        {"id": None, "name": "Anonymous"},
        {"id": world.user.id, "name": "Sara"},
    ]


def test_it_is_the_same_as_the_entry_of_another_change(world):
    values = {
        world.name.db_column: "After",
        world.age.db_column: 7,
        world.due.db_column: "2026-01-31",
        world.password.db_column: "secret-word",
        world.client_field.db_column: [world.linked.id],
    }

    def entries():
        found = []
        for args in [(), (world.other, world.linked)]:
            [entry] = world.history(*args)
            found.append(
                {k: v for k, v in entry.items() if k not in ("id", "timestamp")}
            )
        RowHistory.objects.all().delete()
        return found

    world.edit(values, world.token)
    by_link = entries()
    empty = {**dict.fromkeys(values), world.client_field.db_column: []}
    empty |= {world.name.db_column: "Before", world.age.db_column: 1}
    url = reverse(
        "api:database:rows:item",
        kwargs={"table_id": world.table.id, "row_id": world.row.id},
    )
    for body in (empty, values):
        RowHistory.objects.all().delete()
        response = world.client.patch(
            url, body, format="json", HTTP_AUTHORIZATION=f"JWT {world.token}"
        )
        assert response.status_code == 200, response.json()

    assert by_link == entries()
    assert "secret-word" not in str(by_link)


def test_nothing_is_kept_when_the_history_is_off(world, settings):
    settings.JADAWEL_ROW_HISTORY_RETENTION_DAYS = 0

    world.edit({world.name.db_column: "After"})

    assert not RowHistory.objects.exists()


def test_an_open_window_gets_the_entry(world, django_capture_on_commit_callbacks):
    with patch("jadawel.ws.registries.broadcast_many_to_channel_group") as broadcast:
        with django_capture_on_commit_callbacks(execute=True):
            world.edit({world.name.db_column: "After"})

    [call] = [
        call
        for call in broadcast.delay.call_args_list
        if "row_history_updated" in str(call)
    ]
    assert "'user': {'id': None, 'name': 'Anonymous'}" in str(call)
