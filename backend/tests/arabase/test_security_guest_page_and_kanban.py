"""The page feed and the board answer nothing about a field the guest can't see."""

from unittest.mock import patch

from django.shortcuts import reverse

import pytest
from rest_framework.status import HTTP_200_OK

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.contrib.database.views.models import SORT_ORDER_ASC

VIEWS = "arabase.api.html_page.views"


@pytest.fixture
def setup(data_fixture):
    """Two rows whose hidden formulas hold "zzz" and "aaa", in that order."""

    admin = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=admin)
    database = data_fixture.create_database_application(workspace=workspace)
    table = data_fixture.create_database_table(database=database)
    secret = data_fixture.create_database_table(database=database)
    name = data_fixture.create_text_field(table=table, name="Name", primary=True)
    secret_name = data_fixture.create_text_field(
        table=secret, name="Name", primary=True
    )
    status = data_fixture.create_single_select_field(table=table, name="Status")
    link = FieldHandler().create_field(
        admin, table, "link_row", name="Link", link_row_table=secret
    )
    formula = FieldHandler().create_field(
        admin,
        table,
        "formula",
        name="Formula",
        formula="join(lookup('Link', 'Name'), ',')",
    )
    row_ids = []
    for value in ("zzz", "aaa"):
        secret_row = RowHandler().create_row(
            admin, secret, {f"field_{secret_name.id}": value}
        )
        row = RowHandler().create_row(
            admin,
            table,
            {f"field_{name.id}": "visible", f"field_{link.id}": [secret_row.id]},
        )
        row_ids.append(row.id)

    handler = ViewHandler()
    page = handler.create_view(admin, table, "html_page", name="Page")
    board = handler.create_view(
        admin, table, "kanban", name="Board", single_select_field=status
    )
    for view in (page, board):
        handler.create_sort(admin, view, formula, SORT_ORDER_ASC)

    guest, token = data_fixture.create_user_and_token()
    workspace_user = data_fixture.create_user_workspace(
        workspace=workspace, user=guest, permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    TableGrant.objects.create(
        workspace_user=workspace_user, table=table, level=TableAccessLevel.VIEWER
    )
    return {
        "headers": {"HTTP_AUTHORIZATION": f"JWT {token}"},
        "page": reverse(
            "api:database:views:html_page:list", kwargs={"view_id": page.id}
        ),
        "board": reverse(
            "api:database:views:kanban:view", kwargs={"view_id": board.id}
        ),
        "stack": reverse(
            "api:database:views:kanban:stack_rows",
            kwargs={"view_id": board.id, "select_option_id": "null"},
        ),
        "row_ids": row_ids,
        "field_ids": {name.id, status.id, link.id, formula.id},
    }


@pytest.fixture
def fetch(api_client, setup):
    def _fetch(name, **params):
        response = api_client.get(setup[name], params, **setup["headers"])
        assert response.status_code == HTTP_200_OK, response.json()
        return response.json()

    return _fetch


def count(name, body):
    if name == "board":
        return sum(stack["count"] for stack in body["stacks"])
    return body["count"]


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["page", "board", "stack"])
def test_a_guest_can_not_search_in_a_hidden_field(fetch, name):
    assert count(name, fetch(name, search="visible", search_mode="compat")) == 2
    assert count(name, fetch(name, search="zzz", search_mode="compat")) == 0


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["page", "stack"])
def test_a_sort_on_a_hidden_field_does_not_tell_its_order(fetch, setup, name):
    assert [row["id"] for row in fetch(name)["results"]] == setup["row_ids"]


@pytest.mark.django_db
def test_no_searchable_field_does_not_mean_every_field(fetch, setup):
    """All fields hidden left an empty list, which was read as no limit at all."""

    with (
        patch(
            f"{VIEWS}.get_hidden_field_ids_for_view_user",
            return_value=setup["field_ids"],
        ),
        patch(f"{VIEWS}.page_feed_projection", return_value=setup["field_ids"]),
    ):
        # With nothing to search in, the answer must not depend on the term.
        found, not_found = [
            fetch("page", search=term, search_mode="compat")["count"]
            for term in ("zzz", "nothing has this")
        ]
    assert found == not_found
