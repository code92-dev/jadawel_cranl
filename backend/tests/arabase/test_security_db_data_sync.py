"""A stored data sync password must not be sent anywhere but where it was set for."""

from unittest.mock import patch

from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from jadawel.contrib.database.data_sync.models import PostgreSQLDataSync
from jadawel.contrib.database.data_sync.postgresql_data_sync_type import (
    PostgreSQLDataSyncType,
)

CONNECTION = {
    "postgresql_host": "db.example.com",
    "postgresql_username": "reader",
    "postgresql_port": 5432,
    "postgresql_database": "hr",
    "postgresql_schema": "public",
    "postgresql_table": "people",
    "postgresql_sslmode": "prefer",
}


@pytest.fixture
def no_connection():
    with patch.object(
        PostgreSQLDataSyncType, "get_properties", return_value=[]
    ) as get_properties:
        yield get_properties


@pytest.fixture
def patch_data_sync(api_client, data_fixture, no_connection):
    user, token = data_fixture.create_user_and_token()
    table = data_fixture.create_database_table(user=user)
    data_sync = PostgreSQLDataSync.objects.create(
        table=table, postgresql_password="stored", **CONNECTION
    )

    def send(values):
        response = api_client.patch(
            reverse(
                "api:database:data_sync:item", kwargs={"data_sync_id": data_sync.id}
            ),
            {"synced_properties": [], **values},
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
        )
        data_sync.refresh_from_db()
        return response, data_sync

    return send


@pytest.mark.django_db
@pytest.mark.parametrize(
    "values",
    [
        {"postgresql_host": "attacker.example.com"},
        {"postgresql_port": 5433},
        {"postgresql_username": "admin"},
        {"postgresql_database": "finance"},
        {"postgresql_schema": "private"},
        {"postgresql_table": "salaries"},
        {"postgresql_sslmode": "disable"},
    ],
)
def test_changing_the_connection_target_needs_the_password(
    patch_data_sync, no_connection, values
):
    response, data_sync = patch_data_sync({**CONNECTION, **values})
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_DATA_SYNC_CREDENTIAL_REQUIRED"
    assert data_sync.postgresql_password == "stored"
    for name, value in CONNECTION.items():
        assert getattr(data_sync, name) == value
    no_connection.assert_not_called()

    response, data_sync = patch_data_sync(
        {**CONNECTION, **values, "postgresql_password": "new"}
    )
    assert response.status_code == HTTP_200_OK
    assert data_sync.postgresql_password == "new"
    for name, value in values.items():
        assert getattr(data_sync, name) == value


@pytest.mark.django_db
def test_an_unchanged_connection_target_keeps_the_stored_password(patch_data_sync):
    # The settings form always sends every connection value, the port as a string.
    response, data_sync = patch_data_sync(
        {**CONNECTION, "postgresql_port": "5432", "auto_add_new_properties": True}
    )
    assert response.status_code == HTTP_200_OK
    assert data_sync.postgresql_password == "stored"
    assert data_sync.auto_add_new_properties is True


@pytest.mark.django_db
def test_listing_type_properties_needs_create_table_permission(
    api_client, data_fixture, no_connection
):
    """Listing them makes the server connect to an address the caller chooses."""

    member, member_token = data_fixture.create_user_and_token()
    _, outsider_token = data_fixture.create_user_and_token()
    guest, guest_token = data_fixture.create_user_and_token()
    database = data_fixture.create_database_application(user=member)
    data_fixture.create_user_workspace(
        workspace=database.workspace,
        user=guest,
        permissions=WORKSPACE_USER_PERMISSION_GUEST,
    )

    def post(token, database_id=database.id):
        return api_client.post(
            reverse(
                "api:database:data_sync:properties",
                kwargs={"database_id": database_id},
            ),
            {"type": "postgresql", "postgresql_password": "any", **CONNECTION},
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
        )

    response = post(outsider_token)
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_USER_NOT_IN_GROUP"
    response = post(guest_token)
    assert response.status_code == HTTP_401_UNAUTHORIZED
    assert response.json()["error"] == "PERMISSION_DENIED"
    response = post(member_token, database_id=0)
    assert response.status_code == HTTP_404_NOT_FOUND
    assert response.json()["error"] == "ERROR_APPLICATION_DOES_NOT_EXIST"
    no_connection.assert_not_called()

    response = post(member_token)
    assert response.status_code == HTTP_200_OK
    no_connection.assert_called_once()
