"""A field that reads a hidden field is hidden too (docs/TABLE_LEVEL_ACCESS_PLAN.md).

The hook looked one step back only, so a formula over the hidden lookup, or a lookup
into another granted table that has one, still handed the secret value out.
"""

from django.shortcuts import reverse

import pytest
from rest_framework.status import HTTP_200_OK

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.hidden_fields import hidden_field_ids_for_guest
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.ws.registries import page_registry


@pytest.mark.django_db
def test_fields_that_read_a_hidden_field_are_hidden(data_fixture):
    admin = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=admin)
    database = data_fixture.create_database_application(workspace=workspace)
    orders, clients, salaries = [
        data_fixture.create_database_table(database=database) for _ in range(3)
    ]
    for table in (orders, clients, salaries):
        data_fixture.create_text_field(table=table, name="Name", primary=True)

    def create(table, type_name, name, **values):
        return FieldHandler().create_field(admin, table, type_name, name=name, **values)

    create(clients, "text", "Note")
    salary_link = create(clients, "link_row", "Salary", link_row_table=salaries)
    client_link = create(orders, "link_row", "Client", link_row_table=clients)

    lookup = create(clients, "formula", "A", formula="join(lookup('Salary','Name'),'')")
    over_lookup = create(clients, "formula", "B", formula="upper(field('A'))")
    through_granted = create(
        orders, "formula", "C", formula="join(lookup('Client','B'),'')"
    )
    over_that = create(orders, "formula", "D", formula="field('C')")
    create(orders, "formula", "E", formula="join(lookup('Client','Note'),'')")
    create(orders, "formula", "F", formula="field('Name')")

    guest = data_fixture.create_user()
    workspace_user = data_fixture.create_user_workspace(
        workspace=workspace, user=guest, permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    for table in (orders, clients):
        TableGrant.objects.create(
            workspace_user=workspace_user, table=table, level=TableAccessLevel.VIEWER
        )

    assert hidden_field_ids_for_guest(guest, clients) == {
        salary_link.id,
        lookup.id,
        over_lookup.id,
    }
    assert hidden_field_ids_for_guest(guest, orders) == {
        through_granted.id,
        over_that.id,
    }
    assert client_link.id not in hidden_field_ids_for_guest(guest, orders)
    assert hidden_field_ids_for_guest(admin, orders) == set()


@pytest.fixture
def hidden_primary(data_fixture):
    """Clients' primary field reads the salaries, and orders link to clients."""

    admin, admin_token = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=admin)
    database = data_fixture.create_database_application(workspace=workspace)
    orders, clients, salaries = [
        data_fixture.create_database_table(database=database) for _ in range(3)
    ]
    names = [
        data_fixture.create_text_field(table=table, name="Name", primary=True)
        for table in (orders, clients, salaries)
    ]

    def create(table, type_name, name, **values):
        return FieldHandler().create_field(admin, table, type_name, name=name, **values)

    salary_link = create(clients, "link_row", "Salary", link_row_table=salaries)
    client_link = create(orders, "link_row", "Client", link_row_table=clients)
    secret = create(
        clients, "formula", "Secret", formula="join(lookup('Salary','Name'),'')"
    )
    FieldHandler().change_primary_field(admin, clients, secret)

    def add(table, values):
        return RowHandler().create_row(admin, table, values)

    salary = add(salaries, {f"field_{names[2].id}": "zzsecret"})
    client = add(
        clients,
        {f"field_{names[1].id}": "Client", f"field_{salary_link.id}": [salary.id]},
    )
    add(orders, {f"field_{names[0].id}": "O", f"field_{client_link.id}": [client.id]})

    guest, token = data_fixture.create_user_and_token()
    workspace_user = data_fixture.create_user_workspace(
        workspace=workspace, user=guest, permissions=WORKSPACE_USER_PERMISSION_GUEST
    )
    for table in (orders, clients):
        TableGrant.objects.create(
            workspace_user=workspace_user, table=table, level=TableAccessLevel.VIEWER
        )
    return {
        "admin_token": admin_token,
        "token": token,
        "guest": guest,
        "orders": orders,
        "clients": clients,
        "client": client,
        "client_link": client_link,
    }


@pytest.mark.django_db
def test_row_names_of_a_hidden_primary_field_are_neutral(api_client, hidden_primary):
    table, row = hidden_primary["clients"], hidden_primary["client"]

    def names(token):
        response = api_client.get(
            reverse("api:database:rows:names"),
            {f"table__{table.id}": row.id},
            HTTP_AUTHORIZATION=f"JWT {token}",
        )
        assert response.status_code == HTTP_200_OK
        return response.json()

    assert names(hidden_primary["admin_token"]) == {
        str(table.id): {str(row.id): "zzsecret"}
    }
    assert names(hidden_primary["token"]) == {
        str(table.id): {str(row.id): f"unnamed row {row.id}"}
    }


@pytest.mark.django_db
def test_a_link_to_a_table_with_a_hidden_primary_field_is_hidden(
    api_client, hidden_primary
):
    orders, link = hidden_primary["orders"], hidden_primary["client_link"]

    def list_rows(token):
        response = api_client.get(
            reverse("api:database:rows:list", kwargs={"table_id": orders.id}),
            HTTP_AUTHORIZATION=f"JWT {token}",
        )
        assert response.status_code == HTTP_200_OK
        return response.json()["results"][0]

    assert list_rows(hidden_primary["admin_token"])[f"field_{link.id}"][0]["value"] == (
        "zzsecret"
    )
    row = list_rows(hidden_primary["token"])
    assert f"field_{link.id}" not in row
    assert "zzsecret" not in str(row)

    # The realtime events of the same table leave it out as well.
    restriction = page_registry.get("table").get_payload_restriction(
        hidden_primary["guest"], orders.id
    )
    payload = {"type": "rows_created", "rows": [{f"field_{link.id}": "zzsecret"}]}
    assert restriction.restrict(payload)["rows"] == [{}]
