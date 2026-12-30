"""Importing with an upsert configuration changes rows, so it needs that permission."""

from unittest.mock import patch

from django.shortcuts import reverse

import pytest
from rest_framework.status import HTTP_401_UNAUTHORIZED

from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.operations import UpdateDatabaseRowOperationType
from jadawel.core.exceptions import PermissionDenied
from jadawel.core.handler import CoreHandler
from jadawel.core.jobs.models import Job
from jadawel.core.utils import Progress


@pytest.fixture
def setup(data_fixture):
    user, token = data_fixture.create_user_and_token()
    table = data_fixture.create_database_table(user=user)
    name = data_fixture.create_text_field(table=table, name="Name", primary=True)
    age = data_fixture.create_text_field(table=table, name="Age", order=1)
    row = RowHandler().create_row(
        user, table, {f"field_{name.id}": "Alice", f"field_{age.id}": "30"}
    )
    return user, token, table, name, age, row


@pytest.fixture
def without_update_permission():
    original = CoreHandler.check_permissions

    def check_permissions(self, actor, operation_name, *args, **kwargs):
        if operation_name == UpdateDatabaseRowOperationType.type:
            raise PermissionDenied(actor)
        return original(self, actor, operation_name, *args, **kwargs)

    with patch.object(CoreHandler, "check_permissions", check_permissions):
        yield


def upsert_on(field):
    return {"upsert_fields": [field.id], "upsert_values": [["Alice"]]}


@pytest.mark.django_db
def test_upsert_import_needs_update_permission(setup, without_update_permission):
    user, _, table, name, age, row = setup

    with pytest.raises(PermissionDenied):
        RowHandler().import_rows(
            user,
            table,
            data=[["Alice", "99"]],
            configuration=upsert_on(name),
            progress=Progress(100),
        )
    row.refresh_from_db()
    assert getattr(row, f"field_{age.id}") == "30"

    # Only creating rows still works.
    created, errors = RowHandler().import_rows(user, table, data=[["Alice", "99"]])
    assert len(created) == 1
    assert errors == {}


@pytest.mark.django_db
def test_upsert_import_endpoint_needs_update_permission(
    api_client, setup, without_update_permission
):
    _, token, table, name, _, _ = setup
    response = api_client.post(
        reverse("api:database:tables:import_async", kwargs={"table_id": table.id}),
        {"data": [["Alice", "99"]], "configuration": upsert_on(name)},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {token}",
    )
    assert response.status_code == HTTP_401_UNAUTHORIZED
    assert response.json()["error"] == "PERMISSION_DENIED"
    assert Job.objects.count() == 0


@pytest.mark.django_db
def test_upsert_import_still_updates_rows(setup):
    user, _, table, name, age, row = setup
    created, errors = RowHandler().import_rows(
        user,
        table,
        data=[["Alice", "99"]],
        configuration=upsert_on(name),
        progress=Progress(100),
    )
    assert created == []
    assert errors == {}
    row.refresh_from_db()
    assert getattr(row, f"field_{age.id}") == "99"


@pytest.mark.django_db
def test_upsert_import_skips_fields_the_user_can_not_write(setup):
    user, _, table, name, age, row = setup
    with patch.object(
        RowHandler, "_check_write_fields_values_permissions", return_value=[age]
    ):
        RowHandler().import_rows(
            user,
            table,
            data=[["Alice", "99"]],
            configuration=upsert_on(name),
            progress=Progress(100),
        )
    row.refresh_from_db()
    assert getattr(row, f"field_{age.id}") == "30"
