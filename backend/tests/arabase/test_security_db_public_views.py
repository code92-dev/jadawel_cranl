"""A visitor of a shared view must not learn anything about its hidden fields.

An ad hoc filter answers "does a hidden value match this", which is enough to read
the value piece by piece, so it has to be refused like a hidden field in the rows is.
"""

import json

from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
)

from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler


def grouped_filter(field, value):
    return {
        "filters": json.dumps(
            {
                "filter_type": "AND",
                "filters": [{"field": field.id, "type": "contains", "value": value}],
            }
        )
    }


def simple_filter(field, value):
    return {f"filter__field_{field.id}__contains": value}


@pytest.mark.django_db
@pytest.mark.parametrize("view_type", ["grid", "gallery"])
@pytest.mark.parametrize("build_filter", [grouped_filter, simple_filter])
def test_adhoc_filters_are_refused_when_every_field_is_hidden(
    api_client, data_fixture, view_type, build_filter
):
    user = data_fixture.create_user()
    table = data_fixture.create_database_table(user=user)
    field = data_fixture.create_text_field(table=table, primary=True)
    table.get_model().objects.create(**{f"field_{field.id}": "secret"})
    view = getattr(data_fixture, f"create_{view_type}_view")(
        table=table, user=user, public=True, create_options=False
    )
    option = getattr(data_fixture, f"create_{view_type}_view_field_option")(
        view, field, hidden=True
    )
    url = reverse(
        f"api:database:views:{view_type}:public_rows", kwargs={"slug": view.slug}
    )

    for value in ("secret", "other"):
        response = api_client.get(url, build_filter(field, value))
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"

    option.hidden = False
    option.save()
    response = api_client.get(url, build_filter(field, "secret"))
    assert response.status_code == HTTP_200_OK
    assert response.json()["count"] == 1
    response = api_client.get(url, build_filter(field, "other"))
    assert response.json()["count"] == 0


@pytest.mark.django_db
def test_public_aggregations_leave_a_hidden_group_by_field_out(
    api_client, data_fixture
):
    user = data_fixture.create_user()
    table = data_fixture.create_database_table(user=user)
    visible = data_fixture.create_text_field(table=table, primary=True)
    hidden = data_fixture.create_text_field(table=table)
    table.get_model().objects.create(
        **{f"field_{visible.id}": "shown", f"field_{hidden.id}": "secret"}
    )
    grid = data_fixture.create_grid_view(
        table=table, user=user, public=True, create_options=False
    )
    for field, is_hidden in ((visible, False), (hidden, True)):
        data_fixture.create_grid_view_field_option(
            grid,
            field,
            hidden=is_hidden,
            aggregation_type="distribution",
            aggregation_raw_type="distribution",
        )
    data_fixture.create_view_group_by(view=grid, field=hidden)
    url = reverse(
        "api:database:views:grid:public-field-aggregations",
        kwargs={"slug": grid.slug},
    )

    response = api_client.get(url)
    assert response.status_code == HTTP_200_OK
    assert list(response.json()) == [f"field_{visible.id}"]

    for build_filter in (grouped_filter, simple_filter):
        response = api_client.get(url, build_filter(hidden, "secret"))
        assert response.status_code == HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "ERROR_FILTER_FIELD_NOT_FOUND"
        response = api_client.get(url, build_filter(visible, "shown"))
        assert response.status_code == HTTP_200_OK


@pytest.mark.django_db
def test_public_link_lookup_refuses_a_hidden_group_by_field(api_client, data_fixture):
    user = data_fixture.create_user()
    table = data_fixture.create_database_table(user=user)
    linked_table = data_fixture.create_database_table(
        user=user, database=table.database
    )
    name = data_fixture.create_text_field(table=table, primary=True)
    linked_name = data_fixture.create_text_field(table=linked_table, primary=True)
    link = FieldHandler().create_field(
        user, table, "link_row", name="Link", link_row_table=linked_table
    )
    linked_row = RowHandler().create_row(
        user, linked_table, {f"field_{linked_name.id}": "secret"}
    )
    RowHandler().create_row(user, table, {f"field_{link.id}": [linked_row.id]})
    grid = data_fixture.create_grid_view(
        table=table, user=user, public=True, create_options=False
    )
    data_fixture.create_grid_view_field_option(grid, name, hidden=False)
    option = data_fixture.create_grid_view_field_option(grid, link, hidden=True)
    data_fixture.create_view_group_by(view=grid, field=link)
    url = reverse(
        "api:database:views:link_row_field_lookup",
        kwargs={"slug": grid.slug, "field_id": link.id},
    )

    response = api_client.get(url)
    assert response.status_code == HTTP_404_NOT_FOUND
    assert response.json()["error"] == "ERROR_FIELD_DOES_NOT_EXIST"

    option.hidden = False
    option.save()
    response = api_client.get(url)
    assert response.status_code == HTTP_200_OK
    assert [row["value"] for row in response.json()["results"]] == ["secret"]
