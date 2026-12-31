"""Somebody who became a viewer is told why the change they made can't be undone."""

from django.shortcuts import reverse

import pytest

from jadawel.core.models import WorkspaceUser
from tests.arabase.viewer_world import World

SESSION = {"HTTP_CLIENTSESSIONID": "session-1"}


@pytest.fixture
def world(data_fixture, api_client):
    world = World(data_fixture, api_client)
    world.webhook.delete()
    return world


def step(world, name):
    response = world.client.patch(
        reverse(f"api:user:{name}"),
        {"scopes": {"table": world.table.id}},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {world.member_token}",
        **SESSION,
    )
    assert response.status_code == 200, response.content
    return response.json()["result_code"]


def set_role(world, permissions):
    WorkspaceUser.objects.filter(user=world.member, workspace=world.workspace).update(
        permissions=permissions
    )


def rename(world, value):
    response = world.client.patch(
        reverse(
            "api:database:rows:item",
            kwargs={"table_id": world.table.id, "row_id": world.row.id},
        ),
        {world.name.db_column: value},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {world.member_token}",
        **SESSION,
    )
    assert response.status_code == 200, response.content


@pytest.mark.django_db
@pytest.mark.undo_redo
def test_an_undo_without_the_right_says_so(world):
    rename(world, "changed")
    set_role(world, "VIEWER")

    assert step(world, "undo") == "PERMISSION_DENIED"
    world.row.refresh_from_db()
    assert getattr(world.row, world.name.db_column) == "changed"
    # It is skipped, as every other step that fails.
    assert step(world, "undo") == "NOTHING_TO_DO"


@pytest.mark.django_db
@pytest.mark.undo_redo
def test_a_redo_without_the_right_says_so(world):
    rename(world, "changed")
    assert step(world, "undo") == "SUCCESS"
    set_role(world, "VIEWER")

    assert step(world, "redo") == "PERMISSION_DENIED"
    world.row.refresh_from_db()
    assert getattr(world.row, world.name.db_column) == "first"
