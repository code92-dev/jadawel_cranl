"""The edit link of a row gives a table guest nothing their level doesn't.

Whoever follows the link reads and changes the row in a form, and nobody asks who they
are. So a guest who only reads never gets it, and an editor doesn't when the form has a
field that is hidden from them (docs/TABLE_LEVEL_ACCESS_PLAN.md).
"""

import json

from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from arabase.permissions.stored_edit_links import without_edit_links
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.utils.row_edit import build_row_edit_url
from jadawel.contrib.database.ws.pages import get_table_payload_restriction
from jadawel.core.cache import local_cache
from jadawel.core.models import WorkspaceUser
from tests.arabase.viewer_world import DB, World

READER, EDITOR = TableAccessLevel.VIEWER, TableAccessLevel.EDITOR


class GuestWorld(World):
    """The world of the viewer, with a guest and a field out of their reach."""

    def __init__(self, data_fixture, api_client):
        super().__init__(data_fixture, api_client)
        self.link = FieldHandler().create_field(
            self.admin,
            self.table,
            "form_view_edit_row",
            name="Edit link",
            form_view_id=self.form.id,
        )
        self.secret_table = data_fixture.create_database_table(database=self.database)
        data_fixture.create_text_field(
            table=self.secret_table, name="Name", primary=True
        )
        self.secret = FieldHandler().create_field(
            self.admin,
            self.table,
            "link_row",
            name="Secret",
            link_row_table=self.secret_table,
        )
        self.model = self.table.get_model()
        data_fixture.create_grid_view_field_option(self.grid, self.link, hidden=False)
        self.guest, self.guest_token = self.add_user(WORKSPACE_USER_PERMISSION_GUEST)
        self.url = build_row_edit_url(
            str(self.value(field=self.link)), self.form, self.link.id
        )
        self.edit_row = (
            DB + "views:form:edit_row",
            {"slug": self.form.slug, "row_token": self.url.split("edit_token=")[1]},
        )

    def grant(self, level, user=None):
        TableGrant.objects.update_or_create(
            workspace_user=WorkspaceUser.objects.get(
                user=user or self.guest, workspace=self.workspace
            ),
            table=self.table,
            defaults={"level": level},
        )
        local_cache.clear()

    def ask_for_the_secret(self):
        """The form asks for a field that is hidden from the guest."""

        self.fixture.create_form_view_field_option(
            self.form, self.secret, enabled=True, required=False
        )

    def share(self):
        self.form.public = True
        self.form.save()

    def answers(self, token):
        """All the ways to read a row or a field of the table."""

        table = {"table_id": self.table.id}
        for name, kwargs in [
            (DB + "fields:list", table),
            (DB + "rows:list", table),
            (DB + "rows:item", {**table, "row_id": self.row.id}),
            (DB + "views:list", table),
            (DB + "views:grid:list", {"view_id": self.grid.id}),
        ]:
            response = self.request(token, "get", name, kwargs)
            assert response.status_code == HTTP_200_OK, response.content
            yield response.content.decode()


@pytest.fixture
def world(data_fixture, api_client):
    return GuestWorld(data_fixture, api_client)


def shows_the_link(world, token):
    text = "".join(world.answers(token))
    return "Edit link" in text or "edit_token" in text or world.link.db_column in text


@pytest.mark.django_db
@pytest.mark.parametrize(
    "level,asks_for_the_secret,sees_the_link",
    [(READER, False, False), (READER, True, False)]
    + [(EDITOR, False, True), (EDITOR, True, False)],
)
def test_who_sees_and_uses_the_link(world, level, asks_for_the_secret, sees_the_link):
    world.grant(level)
    world.share()
    if asks_for_the_secret:
        world.ask_for_the_secret()
    values = {world.name.db_column: "changed"}

    assert shows_the_link(world, world.guest_token) is sees_the_link
    assert shows_the_link(world, world.member_token)

    status = HTTP_200_OK if sees_the_link else HTTP_401_UNAUTHORIZED
    read = world.request(world.guest_token, "get", *world.edit_row)
    written = world.request(world.guest_token, "patch", *world.edit_row, values)
    assert (read.status_code, written.status_code) == (status, status)
    assert world.value() == ("changed" if sees_the_link else "first")

    # Whoever isn't signed in goes on as before, and so does a member.
    for change in ("by a visitor", "by a member"):
        extra = (
            {"HTTP_AUTHORIZATION": f"JWT {world.member_token}"}
            if change == "by a member"
            else {}
        )
        response = world.client.patch(
            reverse(world.edit_row[0], kwargs=world.edit_row[1]),
            {world.name.db_column: change},
            format="json",
            **extra,
        )
        assert response.status_code == HTTP_200_OK, response.content
        assert world.value() == change


@pytest.mark.django_db
def test_a_guest_of_another_table_does_not_use_the_link(world):
    world.share()
    TableGrant.objects.create(
        workspace_user=WorkspaceUser.objects.get(user=world.guest),
        table=world.secret_table,
        level=EDITOR,
    )

    refused = world.request(
        world.guest_token, "patch", *world.edit_row, {world.name.db_column: "changed"}
    )

    assert refused.status_code == HTTP_401_UNAUTHORIZED, refused.content
    assert world.value() == "first"
    assert without_edit_links(world.guest, [world.url]) == []


@pytest.mark.django_db
def test_a_reading_guest_fills_in_only_a_form_that_is_shared(world):
    # Without the field that already makes a visitor of any guest.
    FieldHandler().delete_field(world.admin, world.secret)
    submit = (DB + "views:form:submit", {"slug": world.form.slug})
    values = {world.name.db_column: "sent"}

    def send(level):
        world.grant(level)
        return world.request(world.guest_token, "post", *submit, values).status_code

    assert send(READER) == HTTP_404_NOT_FOUND
    assert send(EDITOR) == HTTP_200_OK
    # Looking at it is reading a view of their table.
    world.grant(READER)
    read = world.request(world.guest_token, "get", *submit)
    assert read.status_code == HTTP_200_OK

    world.share()
    assert send(READER) == HTTP_200_OK


@pytest.mark.django_db
def test_an_open_window_follows_what_the_form_asks_for(world):
    values = {world.name.db_column: "first", world.link.db_column: world.url}
    payload = {
        "type": "rows_updated",
        "table_id": world.table.id,
        "rows": [values],
        "metadata": {},
    }

    def seen(level):
        world.grant(level)
        restriction = get_table_payload_restriction(world.guest, world.table.id)
        return restriction, restriction.restrict(payload)["rows"][0]

    without_link = {world.name.db_column: "first"}
    assert seen(READER)[1] == without_link
    restriction, row = seen(EDITOR)
    assert row == values

    world.ask_for_the_secret()
    changed = {
        "type": "view_field_options_updated",
        "view_id": world.form.id,
        "field_options": {world.secret.id: {"enabled": True}},
    }
    assert restriction.is_outdated_by(changed)
    assert seen(EDITOR)[1] == without_link
    # The width of a column of a grid changes nothing.
    changed["field_options"] = {world.secret.id: {"width": 100}}
    assert not restriction.is_outdated_by(changed)


@pytest.mark.django_db
def test_a_copied_link_and_search_tell_a_reading_guest_nothing(world):
    world.model.objects.filter(id=world.row.id).update(
        **{world.name.db_column: f"See {world.url}"}
    )
    row = (DB + "rows:item", {"table_id": world.table.id, "row_id": world.row.id})

    def copy(level):
        world.grant(level)
        return world.request(world.guest_token, "get", *row).json()[
            world.name.db_column
        ]

    assert copy(EDITOR) == f"See {world.url}"
    assert copy(READER) == "See "

    def found(level):
        world.grant(level)
        cell = str(world.value(field=world.link))
        url = reverse(DB + "rows:list", kwargs={"table_id": world.table.id})
        response = world.client.get(
            url,
            {"search": cell, "search_mode": "compat"},
            HTTP_AUTHORIZATION=f"JWT {world.guest_token}",
        )
        return response.json()["count"]

    assert found(READER) == 0


@pytest.mark.django_db
@pytest.mark.parametrize("level", [READER, EDITOR])
def test_a_workspace_viewer_with_a_grant_stays_a_viewer(world, level):
    world.grant(level, user=world.viewer)
    world.share()

    assert not shows_the_link(world, world.viewer_token)
    refused = world.request(
        world.viewer_token, "patch", *world.edit_row, {world.name.db_column: "changed"}
    )
    assert refused.status_code == HTTP_401_UNAUTHORIZED, refused.content
    assert without_edit_links(world.viewer, [world.url]) == []
    row = {world.name.db_column: "first", world.link.db_column: world.url}
    payload = {
        "type": "rows_created",
        "table_id": world.table.id,
        "rows": [row],
        "metadata": {},
    }
    local_cache.clear()
    restriction = get_table_payload_restriction(world.viewer, world.table.id)
    assert "edit_token" not in json.dumps(restriction.restrict(payload))
