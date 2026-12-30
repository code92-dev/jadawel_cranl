"""The ways a form changes a row without a right to change rows, for a viewer.

An edit row field shows a link that opens its row in a form, and whoever has the link
can change the row: it works without signing in. So it is no data a viewer may read. A
form that isn't shared is filled in by the members of the workspace, on the strength
of being one.
"""

import csv
from io import StringIO

from django.core.files.storage import FileSystemStorage
from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from jadawel.contrib.database.export.handler import ExportHandler
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.ws.pages import get_table_payload_restriction
from jadawel.core.cache import local_cache
from tests.arabase.viewer_world import DB, World


@pytest.fixture
def world(data_fixture, api_client):
    world = World(data_fixture, api_client)
    world.link = FieldHandler().create_field(
        world.admin,
        world.table,
        "form_view_edit_row",
        name="Edit link",
        form_view_id=world.form.id,
    )
    data_fixture.create_grid_view_field_option(world.grid, world.link, hidden=False)
    return world


def share(world, shared=True):
    world.form.public = shared
    world.form.save()


def edit_token(world):
    rows = world.request(
        world.member_token, "get", DB + "rows:list", {"table_id": world.table.id}
    ).json()["results"]
    return rows[0][world.link.db_column].split("edit_token=")[1]


@pytest.mark.django_db
def test_a_viewer_never_gets_the_link(world):
    table = {"table_id": world.table.id}
    listings = [
        (DB + "fields:list", table),
        (DB + "rows:list", table),
        (DB + "rows:item", {**table, "row_id": world.row.id}),
        (DB + "views:grid:list", {"view_id": world.grid.id}),
    ]

    def content(token, listing):
        response = world.request(token, "get", *listing)
        assert response.status_code == HTTP_200_OK, response.content
        return response.content.decode()

    for listing in listings:
        assert "Edit link" in content(world.member_token, listing) or (
            "edit_token=" in content(world.member_token, listing)
        )
        assert "Edit link" not in content(world.viewer_token, listing)
        assert "edit_token=" not in content(world.viewer_token, listing)
        # Nothing else is missing.
        assert "Name" in content(world.viewer_token, listing) or (
            world.name.db_column in content(world.viewer_token, listing)
        )


@pytest.mark.django_db
@pytest.mark.parametrize("with_view", [True, False])
def test_an_export_of_a_viewer_leaves_the_link_out(world, with_view, tmp_path, mocker):
    storage = FileSystemStorage(location=str(tmp_path), base_url="http://localhost")
    for module in ("jadawel.contrib.database.export.handler", "jadawel.core.storage"):
        mocker.patch(f"{module}.get_default_storage", return_value=storage)

    def header(user):
        local_cache.clear()
        job = ExportHandler.create_pending_export_job(
            user,
            world.table,
            world.grid if with_view else None,
            {
                "exporter_type": "csv",
                "csv_column_separator": ",",
                "csv_include_header": True,
                "export_charset": "utf-8",
            },
        )
        job = ExportHandler.run_export_job(job)
        path = ExportHandler.export_file_path(job.exported_file_name)
        with storage.open(path) as file:
            text = file.read().decode("utf-8-sig")
        return next(csv.reader(StringIO(text)))

    assert header(world.member) == ["id", "Name", "City", "Edit link"]
    assert header(world.viewer) == ["id", "Name", "City"]


@pytest.mark.django_db
def test_an_open_window_of_a_viewer_never_gets_the_link(world):
    def restriction(user):
        local_cache.clear()
        return get_table_payload_restriction(user, world.table.id)

    values = {
        "id": world.row.id,
        world.name.db_column: "first",
        world.link.db_column: "https://jadawel.example/form/x/?edit_token=y",
    }
    payload = {
        "type": "rows_updated",
        "table_id": world.table.id,
        "rows": [values],
        "rows_before_update": [values],
        "updated_field_ids": [world.name.id],
        "metadata": {},
    }

    assert restriction(world.member) is None
    seen = restriction(world.viewer).restrict(payload)
    assert seen["rows"] == [{"id": world.row.id, world.name.db_column: "first"}]
    assert seen["rows_before_update"] == seen["rows"]


@pytest.mark.django_db
def test_a_link_field_that_is_added_stays_out_of_an_open_window(world):
    FieldHandler().delete_field(world.admin, world.link)
    before = get_table_payload_restriction(world.viewer, world.table.id)
    # A table without such a field is seen as it is, also an event nobody listed.
    event = {"type": "something_new", "table_id": world.table.id, "rows": [1]}
    assert before.restrict(event) is event

    link = FieldHandler().create_field(
        world.admin,
        world.table,
        "form_view_edit_row",
        name="Second link",
        form_view_id=world.form.id,
    )
    payload = {
        "type": "field_created",
        "field": {"id": link.id, "table_id": world.table.id},
        "related_fields": [],
    }

    assert before.is_outdated_by(payload)
    after = get_table_payload_restriction(world.viewer, world.table.id)
    assert after.restrict(payload, before) is None
    assert after.restrict(event, before) is None


@pytest.mark.django_db
def test_a_viewer_cannot_use_a_link_they_know(world):
    share(world)
    item = (
        DB + "views:form:edit_row",
        {"slug": world.form.slug, "row_token": edit_token(world)},
    )
    values = {world.name.db_column: "changed"}

    read = world.request(world.viewer_token, "get", *item)
    written = world.request(world.viewer_token, "patch", *item, values)

    assert read.status_code == HTTP_401_UNAUTHORIZED, read.content
    assert written.status_code == HTTP_401_UNAUTHORIZED, written.content
    assert written.json()["error"] == "PERMISSION_DENIED"
    assert world.value() == "first"

    # Everyone else with the link goes on as before.
    outsider, outsider_token = world.fixture.create_user_and_token()
    for token in (world.member_token, outsider_token):
        assert world.request(token, "patch", *item, values).status_code == HTTP_200_OK
    signed_out = world.client.patch(
        reverse(item[0], kwargs=item[1]),
        {world.name.db_column: "by a visitor"},
        format="json",
    )
    assert signed_out.status_code == HTTP_200_OK
    assert world.value() == "by a visitor"


@pytest.mark.django_db
def test_a_viewer_only_fills_in_a_form_that_is_shared_with_everyone(world):
    # Without the field, which already makes a visitor of the viewer.
    FieldHandler().delete_field(world.admin, world.link)
    submit = (DB + "views:form:submit", {"slug": world.form.slug})
    values = {world.name.db_column: "sent"}

    refused = world.request(world.viewer_token, "post", *submit, values)
    by_member = world.request(world.member_token, "post", *submit, values)

    assert refused.status_code == HTTP_404_NOT_FOUND, refused.content
    assert by_member.status_code == HTTP_200_OK, by_member.content
    assert world.model.objects.count() == 3
    # They can still look at it.
    assert world.request(world.viewer_token, "get", *submit).status_code == HTTP_200_OK

    share(world)
    world.form.set_password("password")
    world.form.save()
    locked = world.request(world.viewer_token, "post", *submit, values)
    assert locked.status_code == HTTP_401_UNAUTHORIZED, locked.content

    world.form.public_view_password = ""
    world.form.save()
    shared = world.request(world.viewer_token, "post", *submit, values)
    assert shared.status_code == HTTP_200_OK, shared.content
    signed_out = world.client.post(
        reverse(submit[0], kwargs=submit[1]), values, format="json"
    )
    assert signed_out.status_code == HTTP_200_OK
    assert world.model.objects.count() == 5
