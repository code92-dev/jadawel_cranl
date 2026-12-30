from importlib import import_module

from django.contrib.auth import get_user_model
from django.db import connection

import pytest
from oauth2_provider.models import AccessToken, Grant, RefreshToken

from jadawel.core.mcp.models import MCPEndpoint
from tests.jadawel.core.mcp.oauth.helpers import obtain_tokens

migration = import_module("jadawel.core.migrations.0122_mcp_oauth_user_delete_cascade")


@pytest.fixture
def migrated(db):
    """The test database may be made from the models, without the migrations."""

    with connection.schema_editor() as schema_editor:
        migration.forward(None, schema_editor)


def _on_delete_of_user_links() -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT conrelid::regclass::text, confdeltype
            FROM pg_constraint
            WHERE contype = 'f' AND confrelid = 'auth_user'::regclass
              AND conrelid::regclass::text LIKE 'oauth2_provider_%'
            """
        )
        return dict(cursor.fetchall())


@pytest.mark.django_db
def test_a_version_without_the_sign_in_can_delete_a_user(
    migrated, client, api_client, data_fixture
):
    user, jwt = data_fixture.create_user_and_token()
    tokens = obtain_tokens(
        client, api_client, jwt, data_fixture.create_workspace(user=user)
    )
    # A user with only rows in the sign-in's tables, which such a version doesn't know.
    other = get_user_model().objects.create(username="left@example.com")
    for model in (RefreshToken, AccessToken, Grant):
        model.objects.filter(user=user).update(user=other)
    assert AccessToken.objects.filter(user=other).exists()

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM auth_user WHERE id = %s", [other.id])
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    assert not RefreshToken.objects.exists()
    assert not AccessToken.objects.exists()
    assert MCPEndpoint.objects.filter(id=tokens["endpoint_id"]).exists()


@pytest.mark.django_db
def test_every_link_from_the_sign_in_to_a_user_cascades(migrated):
    assert _on_delete_of_user_links() == {table: "c" for table in migration.TABLES}

    with connection.schema_editor() as schema_editor:
        migration.reverse(None, schema_editor)
    assert _on_delete_of_user_links() == {table: "a" for table in migration.TABLES}
