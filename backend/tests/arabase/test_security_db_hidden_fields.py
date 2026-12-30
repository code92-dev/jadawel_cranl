"""Reads that must not hand out a field the caller may not see.

The unique values endpoint had no permission check at all. The rest covers a table
guest (docs/TABLE_LEVEL_ACCESS_PLAN.md): a field that reads out of a table they were
never granted is left out of the field list, so no other database endpoint may
return its values, or answer a filter, sort or search on it.
"""

import json

from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
)

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.views.handler import ViewHandler

SECRET = "zzsecret"


class GuestSetup:
    """Two rows in a granted table, the first linked to a row of a secret table."""

    def __init__(self, data_fixture, level=TableAccessLevel.VIEWER):
        self.admin, self.admin_token = data_fixture.create_user_and_token()
        workspace = data_fixture.create_workspace(user=self.admin)
        database = data_fixture.create_database_application(workspace=workspace)
        self.table = data_fixture.create_database_table(database=database)
        secret_table = data_fixture.create_database_table(database=database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        secret_name = data_fixture.create_text_field(
            table=secret_table, name="Name", primary=True
        )
        self.link = FieldHandler().create_field(
            self.admin,
            self.table,
            "link_row",
            name="Link",
            link_row_table=secret_table,
        )
        self.formula = FieldHandler().create_field(
            self.admin,
            self.table,
            "formula",
            name="Formula",
            formula="join(lookup('Link', 'Name'), ',')",
        )
        secret_row = RowHandler().create_row(
            self.admin, secret_table, {f"field_{secret_name.id}": SECRET}
        )
        self.rows = [
            RowHandler().create_row(
                self.admin,
                self.table,
                {
                    f"field_{self.name.id}": "first",
                    f"field_{self.link.id}": [secret_row.id],
                },
            ),
            RowHandler().create_row(
                self.admin, self.table, {f"field_{self.name.id}": "second"}
            ),
        ]
        guest, self.token = data_fixture.create_user_and_token()
        workspace_user = data_fixture.create_user_workspace(
            workspace=workspace,
            user=guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        )
        TableGrant.objects.create(
            workspace_user=workspace_user, table=self.table, level=level
        )

    @property
    def hidden_filters(self):
        return [
            {f"filter__field_{self.formula.id}__contains": SECRET},
            {
                "filters": json.dumps(
                    {
                        "filter_type": "AND",
                        "filters": [
                            {
                                "field": self.formula.id,
                                "type": "contains",
                                "value": SECRET,
                            }
                        ],
                    }
                )
            },
        ]


def get(api_client, url, token, **params):
    return api_client.get(url, params, HTTP_AUTHORIZATION=f"JWT {token}")


@pytest.mark.django_db
def test_unique_values_need_read_access_to_the_table(api_client, data_fixture):
    member, member_token = data_fixture.create_user_and_token()
    _, outsider_token = data_fixture.create_user_and_token()
    table = data_fixture.create_database_table(user=member)
    field = data_fixture.create_text_field(table=table)
    table.get_model().objects.create(**{f"field_{field.id}": SECRET})
    url = reverse(
        "api:database:fields:unique_row_values", kwargs={"field_id": field.id}
    )

    response = get(api_client, url, outsider_token)
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_USER_NOT_IN_GROUP"

    response = get(api_client, url, member_token)
    assert response.status_code == HTTP_200_OK
    assert response.json()["values"] == [SECRET]


@pytest.mark.django_db
def test_unique_values_of_a_hidden_field_are_refused_to_a_guest(
    api_client, data_fixture
):
    setup = GuestSetup(data_fixture)

    def url(field):
        return reverse(
            "api:database:fields:unique_row_values", kwargs={"field_id": field.id}
        )

    response = get(api_client, url(setup.formula), setup.token)
    assert response.status_code == HTTP_404_NOT_FOUND
    assert response.json()["error"] == "ERROR_FIELD_DOES_NOT_EXIST"

    response = get(api_client, url(setup.name), setup.token)
    assert response.status_code == HTTP_200_OK
    assert sorted(response.json()["values"]) == ["first", "second"]

    response = get(api_client, url(setup.formula), setup.admin_token)
    assert response.status_code == HTTP_200_OK
    assert response.json()["values"] == [SECRET]


@pytest.mark.django_db
@pytest.mark.parametrize("with_view", [False, True])
def test_table_rows_leave_hidden_fields_out_for_a_guest(
    api_client, data_fixture, with_view
):
    setup = GuestSetup(data_fixture)
    url = reverse("api:database:rows:list", kwargs={"table_id": setup.table.id})
    params = (
        {"view_id": data_fixture.create_grid_view(table=setup.table).id}
        if with_view
        else {}
    )

    response = get(api_client, url, setup.token, **params)
    assert response.status_code == HTTP_200_OK
    assert [row[f"field_{setup.name.id}"] for row in response.json()["results"]] == [
        "first",
        "second",
    ]
    assert SECRET not in response.content.decode()

    response = get(
        api_client,
        url,
        setup.token,
        include=f"field_{setup.formula.id},field_{setup.link.id}",
        **params,
    )
    assert response.status_code == HTTP_200_OK
    assert SECRET not in response.content.decode()

    for hidden_filter in setup.hidden_filters:
        response = get(api_client, url, setup.token, **hidden_filter, **params)
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"

    response = get(
        api_client, url, setup.token, order_by=f"field_{setup.formula.id}", **params
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_ORDER_BY_FIELD_NOT_FOUND"

    response = get(
        api_client, url, setup.token, search=SECRET, search_mode="compat", **params
    )
    assert response.json()["results"] == []

    response = get(
        api_client,
        url,
        setup.token,
        **{f"field_{setup.link.id}__join": f"field_{setup.name.id}"},
        **params,
    )
    assert response.status_code == HTTP_404_NOT_FOUND

    # What the guest may see can still be sorted, filtered and searched on.
    response = get(
        api_client,
        url,
        setup.token,
        user_field_names="true",
        order_by="-Name",
        **params,
    )
    assert response.status_code == HTTP_200_OK
    assert [row["Name"] for row in response.json()["results"]] == ["second", "first"]
    response = get(
        api_client,
        url,
        setup.token,
        **{f"filter__field_{setup.name.id}__equal": "first"},
        **params,
    )
    assert response.json()["count"] == 1

    # A normal member is not affected.
    response = get(
        api_client, url, setup.admin_token, **setup.hidden_filters[0], **params
    )
    assert response.json()["count"] == 1
    assert SECRET in response.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("view_type", ["grid", "gallery"])
def test_view_rows_refuse_hidden_fields_in_adhoc_options(
    api_client, data_fixture, view_type
):
    setup = GuestSetup(data_fixture)
    view = getattr(data_fixture, f"create_{view_type}_view")(table=setup.table)
    url = reverse(f"api:database:views:{view_type}:list", kwargs={"view_id": view.id})

    for hidden_filter in setup.hidden_filters:
        response = get(api_client, url, setup.token, **hidden_filter)
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"

    response = get(api_client, url, setup.token, order_by=f"field_{setup.formula.id}")
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_ORDER_BY_FIELD_NOT_FOUND"

    response = get(
        api_client,
        url,
        setup.token,
        order_by=f"-field_{setup.name.id}",
        **{f"filter__field_{setup.name.id}__contains": "s"},
    )
    assert response.status_code == HTTP_200_OK
    assert [row[f"field_{setup.name.id}"] for row in response.json()["results"]] == [
        "second",
        "first",
    ]

    response = get(api_client, url, setup.admin_token, **setup.hidden_filters[0])
    assert response.json()["count"] == 1


@pytest.mark.django_db
def test_grid_grouping_refuses_hidden_fields_for_a_guest(api_client, data_fixture):
    setup = GuestSetup(data_fixture)
    grid = data_fixture.create_grid_view(table=setup.table)
    url = reverse("api:database:views:grid:group-by-data", kwargs={"view_id": grid.id})

    response = get(api_client, url, setup.token, group_by=f"field_{setup.formula.id}")
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_ORDER_BY_FIELD_NOT_FOUND"
    response = get(
        api_client,
        url,
        setup.token,
        group_by=f"field_{setup.name.id}",
        **setup.hidden_filters[0],
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"
    response = get(api_client, url, setup.token, group_by=f"field_{setup.name.id}")
    assert response.status_code == HTTP_200_OK
    assert "first" in response.content.decode()

    # A saved grouping on the hidden field must not expose its values either.
    data_fixture.create_view_group_by(view=grid, field=setup.formula)
    response = get(api_client, url, setup.token)
    assert response.status_code == HTTP_200_OK
    assert SECRET not in response.content.decode()
    response = get(
        api_client,
        reverse("api:database:views:grid:list", kwargs={"view_id": grid.id}),
        setup.token,
        include="group_by_metadata",
    )
    assert response.status_code == HTTP_200_OK
    assert SECRET not in response.content.decode()

    response = get(api_client, url, setup.admin_token)
    assert SECRET in response.content.decode()


@pytest.mark.django_db
def test_aggregations_leave_hidden_fields_out_for_a_guest(api_client, data_fixture):
    setup = GuestSetup(data_fixture)
    grid = data_fixture.create_grid_view(table=setup.table)
    ViewHandler().update_field_options(
        view=grid,
        field_options={
            field.id: {
                "aggregation_type": "distribution",
                "aggregation_raw_type": "distribution",
            }
            for field in (setup.formula, setup.name)
        },
    )

    def single_url(field):
        return reverse(
            "api:database:views:grid:field-aggregation",
            kwargs={"view_id": grid.id, "field_id": field.id},
        )

    response = get(
        api_client, single_url(setup.formula), setup.token, type="distribution"
    )
    assert response.status_code == HTTP_404_NOT_FOUND
    assert response.json()["error"] == "ERROR_FIELD_DOES_NOT_EXIST"
    response = get(api_client, single_url(setup.name), setup.token, type="distribution")
    assert response.status_code == HTTP_200_OK

    url = reverse(
        "api:database:views:grid:field-aggregations", kwargs={"view_id": grid.id}
    )
    response = get(api_client, url, setup.token)
    assert response.status_code == HTTP_200_OK
    assert list(response.json()) == [f"field_{setup.name.id}"]
    response = get(api_client, url, setup.token, **setup.hidden_filters[0])
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"

    response = get(api_client, url, setup.admin_token)
    assert SECRET in response.content.decode()


@pytest.mark.django_db
def test_adjacent_row_search_skips_hidden_fields_for_a_guest(api_client, data_fixture):
    setup = GuestSetup(data_fixture)
    url = reverse(
        "api:database:rows:adjacent",
        kwargs={"table_id": setup.table.id, "row_id": setup.rows[0].id},
    )

    # Being found by the search, or not, would confirm the hidden value.
    response = get(api_client, url, setup.token, search=SECRET, search_mode="compat")
    assert response.status_code == HTTP_404_NOT_FOUND

    response = get(api_client, url, setup.token, search="s", search_mode="compat")
    assert response.status_code == HTTP_200_OK
    assert response.json()["id"] == setup.rows[1].id


@pytest.mark.django_db
def test_moving_a_row_returns_no_hidden_values_to_an_editor_guest(
    api_client, data_fixture
):
    setup = GuestSetup(data_fixture, level=TableAccessLevel.EDITOR)
    row = setup.rows[0]
    headers = {"HTTP_AUTHORIZATION": f"JWT {setup.token}"}

    response = api_client.patch(
        reverse(
            "api:database:rows:move",
            kwargs={"table_id": setup.table.id, "row_id": row.id},
        ),
        **headers,
    )
    assert response.status_code == HTTP_200_OK
    assert response.json()[f"field_{setup.name.id}"] == "first"
    assert SECRET not in response.content.decode()


@pytest.mark.django_db(transaction=True)
def test_row_history_leaves_hidden_fields_out_for_a_guest(api_client, data_fixture):
    setup = GuestSetup(data_fixture, level=TableAccessLevel.EDITOR)
    row = setup.rows[0]
    response = api_client.patch(
        reverse(
            "api:database:rows:item",
            kwargs={"table_id": setup.table.id, "row_id": row.id},
        ),
        {f"field_{setup.name.id}": "renamed", f"field_{setup.link.id}": []},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {setup.admin_token}",
    )
    assert response.status_code == HTTP_200_OK
    url = reverse(
        "api:database:rows:history",
        kwargs={"table_id": setup.table.id, "row_id": row.id},
    )

    response = get(api_client, url, setup.admin_token)
    assert SECRET in response.content.decode()

    response = get(api_client, url, setup.token)
    assert response.status_code == HTTP_200_OK
    [entry] = response.json()["results"]
    assert entry["after"] == {f"field_{setup.name.id}": "renamed"}
    assert entry["before"] == {f"field_{setup.name.id}": "first"}
    assert list(entry["fields_metadata"]) == [f"field_{setup.name.id}"]
    assert SECRET not in response.content.decode()
