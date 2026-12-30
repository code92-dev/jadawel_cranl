"""A view's filter on a field somebody can't see keeps deciding which rows they get.

Somebody who may not change a view filters on their own screen, and what they choose
replaces the view's filters. They aren't told of a filter on a hidden field, so they
can't mean to replace it, and without it they got rows the view was made to keep out.
"""

import json
from unittest.mock import patch

from django.shortcuts import reverse

import pytest

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.cache import local_cache

VIEWS = "api:database:views:"


class Setup:
    """
    Four rows: a shared and a secret one of Riyadh, and the same of Alula. The word is
    in a formula that is hidden from the guest and the viewer.
    """

    def __init__(self, data_fixture, client):
        self.fixture = data_fixture
        self.client = client
        self.admin, self.admin_token = data_fixture.create_user_and_token()
        self.workspace = data_fixture.create_workspace(user=self.admin)
        database = data_fixture.create_database_application(workspace=self.workspace)
        self.table = data_fixture.create_database_table(database=database)
        other = data_fixture.create_database_table(database=database)
        self.name = data_fixture.create_text_field(table=self.table, primary=True)
        word = data_fixture.create_text_field(table=other, name="Word", primary=True)
        self.status = data_fixture.create_single_select_field(table=self.table)
        link = FieldHandler().create_field(
            self.admin, self.table, "link_row", name="Link", link_row_table=other
        )
        self.formula = FieldHandler().create_field(
            self.admin,
            self.table,
            "formula",
            name="Formula",
            formula="join(lookup('Link', 'Word'), ',')",
        )
        for text in ("shared", "secret"):
            other_row = RowHandler().create_row(
                self.admin, other, {word.db_column: text}
            )
            for city in ("Riyadh", "Alula"):
                RowHandler().create_row(
                    self.admin,
                    self.table,
                    {
                        self.name.db_column: f"{city} {text}",
                        link.db_column: [other_row.id],
                    },
                )

        _, guest_token = self.add_user(WORKSPACE_USER_PERMISSION_GUEST)
        _, viewer_token = self.add_user("VIEWER")
        self.tokens = {"guest": guest_token, "viewer": viewer_token}

    def add_user(self, permissions):
        user, token = self.fixture.create_user_and_token()
        workspace_user = self.fixture.create_user_workspace(
            workspace=self.workspace, user=user, permissions=permissions
        )
        if permissions == WORKSPACE_USER_PERMISSION_GUEST:
            TableGrant.objects.create(
                workspace_user=workspace_user,
                table=self.table,
                level=TableAccessLevel.VIEWER,
            )
        return user, token

    def create_view(self, view_type, **values):
        if view_type == "kanban":
            values["single_select_field"] = self.status
        self.view = ViewHandler().create_view(
            self.admin, self.table, view_type, name="View", **values
        )
        return self.view

    def add_filter(self, field, value, group=None):
        self.fixture.create_view_filter(
            view=self.view, field=field, type="contains", value=value, group=group
        )

    def names(self, token, view_type="grid", city=None):
        """What somebody sees who filters by the city themselves."""

        url = {
            "grid": (VIEWS + "grid:list", {}),
            "gallery": (VIEWS + "gallery:list", {}),
            "kanban": (VIEWS + "kanban:stack_rows", {"select_option_id": "null"}),
        }[view_type]
        body = self.get(token, *url, city=city)
        return sorted(row[self.name.db_column] for row in body["results"])

    def get(self, token, url_name, kwargs=None, city=None, **params):
        if city is not None:
            condition = {"field": self.name.id, "type": "contains", "value": city}
            params["filters"] = json.dumps(
                {"filter_type": "AND", "filters": [condition] if city else []}
            )
        response = self.client.get(
            reverse(url_name, kwargs={"view_id": self.view.id, **(kwargs or {})}),
            params,
            HTTP_AUTHORIZATION=f"JWT {token}",
        )
        assert response.status_code == 200, response.content
        local_cache.clear()
        return response.json()


@pytest.fixture
def setup(data_fixture, api_client):
    setup = Setup(data_fixture, api_client)
    # The only field hidden from a viewer has no filters worth testing.
    hidden = {setup.table.id: {setup.formula.id}}
    with patch(
        "arabase.permissions.edit_row_links.hidden_field_ids_for_viewer",
        side_effect=lambda user, tables: (
            hidden
            if user.id != setup.admin.id and "VIEWER" in _roles(user)
            else {table.id: set() for table in tables}
        ),
    ):
        yield setup


def _roles(user):
    return set(user.workspaceuser_set.values_list("permissions", flat=True))


@pytest.mark.django_db
@pytest.mark.parametrize("view_type", ["grid", "gallery", "kanban"])
@pytest.mark.parametrize("person", ["guest", "viewer"])
def test_a_filter_on_a_hidden_field_keeps_counting(setup, person, view_type):
    setup.create_view(view_type)
    setup.add_filter(setup.formula, "shared")
    setup.add_filter(setup.name, "Riyadh")
    token = setup.tokens[person]

    assert setup.names(token, view_type) == ["Riyadh shared"]
    # They replace the filter they can see, and only that one.
    assert setup.names(token, view_type, city="Alula") == ["Alula shared"]
    assert setup.names(token, view_type, city="") == ["Alula shared", "Riyadh shared"]

    # Who sees every field replaces every filter, as before.
    assert setup.names(setup.admin_token, view_type, city="Alula") == [
        "Alula secret",
        "Alula shared",
    ]


@pytest.mark.django_db
def test_the_counts_of_the_board_and_the_grid_agree_with_the_rows(setup):
    token = setup.tokens["guest"]
    setup.create_view("kanban")
    setup.add_filter(setup.formula, "shared")
    board = setup.get(token, VIEWS + "kanban:view", city="")
    assert sum(stack["count"] for stack in board["stacks"]) == 2

    setup.create_view("grid")
    setup.add_filter(setup.formula, "shared")
    assert setup.get(token, VIEWS + "grid:list", city="", count="true")["count"] == 2
    ViewHandler().update_field_options(
        view=setup.view,
        field_options={
            setup.name.id: {
                "aggregation_type": "unique_count",
                "aggregation_raw_type": "unique_count",
            }
        },
    )
    footer = setup.get(token, VIEWS + "grid:field-aggregations", city="")
    assert footer[setup.name.db_column] == 2


@pytest.mark.django_db
def test_an_alternative_to_a_hidden_filter_stays_one(setup):
    """The view shows what is shared or in Riyadh. Never more, whoever filters."""

    token = setup.tokens["guest"]
    setup.create_view("grid", filter_type="OR")
    setup.add_filter(setup.formula, "shared")
    setup.add_filter(setup.name, "Riyadh")
    everything = ["Alula shared", "Riyadh secret", "Riyadh shared"]

    assert setup.names(token) == everything
    assert setup.names(token, city="") == everything
    assert setup.names(token, city="Alula") == ["Alula shared"]


@pytest.mark.django_db
def test_groups_of_filters_are_kept_as_far_as_they_are_hidden(setup):
    token = setup.tokens["guest"]
    view = setup.create_view("grid")
    group = setup.fixture.create_view_filter_group(view=view, filter_type="OR")
    inner = setup.fixture.create_view_filter_group(
        view=view, filter_type="AND", parent_group=group
    )
    visible = setup.fixture.create_view_filter_group(view=view, filter_type="OR")
    # Riyadh, and (nothing or (shared and Riyadh))
    setup.add_filter(setup.name, "Riyadh")
    setup.add_filter(setup.name, "Riyadh", group=visible)
    setup.add_filter(setup.name, "nothing", group=group)
    setup.add_filter(setup.formula, "shared", group=inner)

    assert setup.names(token) == ["Riyadh shared"]
    assert setup.names(token, city="") == ["Alula shared", "Riyadh shared"]


@pytest.mark.django_db
def test_disabled_filters_stay_disabled(setup):
    setup.create_view("grid", filters_disabled=True)
    setup.add_filter(setup.formula, "shared")

    assert len(setup.names(setup.tokens["guest"], city="Alula")) == 2
