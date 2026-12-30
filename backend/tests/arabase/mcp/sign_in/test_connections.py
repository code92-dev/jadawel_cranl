"""Approving an assistant, what it then may do and read, and disconnecting it."""

import json
from unittest.mock import patch

from django.conf import settings
from django.urls import reverse

import pytest
from oauth2_provider.models import AccessToken, RefreshToken

from arabase.mcp.protection.models import (
    MCPProtectionLifecycleAudit,
    MCPProtectionLifecycleStatus,
    MCPProtectionPolicy,
    MCPProtectionSafeReason,
)
from jadawel.core.action.signals import action_done
from jadawel.core.handler import CoreHandler
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.models import WorkspaceUser
from jadawel.core.user.utils import generate_session_tokens_for_user
from tests.jadawel.core.mcp.oauth.helpers import (
    authorize_query,
    cimd_client,
    consent_payload,
    enabled_tool_names,
    obtain_tokens,
    pkce_pair,
)
from tests.jadawel.core.mcp.test_mcp_streamable_http import LIST, _call, _post

CONSENT = "api:arabase:mcp_oauth_consent"


@pytest.fixture(autouse=True)
def cimd_fetch():
    from tests.jadawel.core.mcp.oauth.helpers import fake_cimd_fetch

    with patch(
        "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download", fake_cimd_fetch
    ):
        yield


@pytest.fixture
def person(api_client, data_fixture):
    """A signed-in user with a workspace and a table with a secret column."""

    class Person:
        def __init__(self):
            self.user, self.jwt = data_fixture.create_user_and_token()
            self.workspace = data_fixture.create_workspace(user=self.user)
            database = data_fixture.create_database_application(
                workspace=self.workspace
            )
            self.table = data_fixture.create_database_table(database=database)
            self.name = data_fixture.create_text_field(
                table=self.table, name="Name", primary=True
            )
            self.secret = data_fixture.create_text_field(
                table=self.table, name="Secret"
            )
            self.row = self.table.get_model().objects.create(
                **{self.name.db_column: "Sara", self.secret.db_column: "CANARY-42"}
            )

        def api(self, method, name, body=None, **kwargs):
            return getattr(api_client, method)(
                reverse(f"api:arabase:{name}", kwargs=kwargs or None),
                body,
                format="json",
                HTTP_AUTHORIZATION=f"JWT {self.jwt}",
            )

        def consent(self, client_id, **kwargs):
            query = authorize_query(client_id, pkce_pair()[1])
            workspace = kwargs.pop("workspace", self.workspace)
            return self.api(
                "post", "mcp_oauth_consent", consent_payload(query, workspace, **kwargs)
            )

        def consent_info(self, client_id):
            query = authorize_query(client_id, pkce_pair()[1])
            return api_client.get(
                reverse(CONSENT),
                {"query": query},
                HTTP_AUTHORIZATION=f"JWT {self.jwt}",
            ).json()

        def rows(self, tokens):
            response = _post(
                _call("list_table_rows", {"table_id": self.table.id}),
                tokens["access_token"],
            )
            assert response.status_code == 200, response.text
            return response.json()["result"]

    return Person()


@pytest.mark.django_db
def test_nothing_protected_has_to_be_confirmed(client, person):
    client_id = cimd_client(client)
    response = person.consent(client_id, confirm_empty_policy=False)
    assert response.status_code == 400
    assert "confirm_empty_policy" in response.json()
    assert not MCPEndpoint.objects.exists()

    assert person.consent(client_id).status_code == 200
    policy = MCPProtectionPolicy.objects.get()
    assert policy.lifecycle_status == MCPProtectionLifecycleStatus.ACTIVE
    assert not policy.protected_fields.exists()

    # It is asked again every time, as long as nothing is protected.
    response = person.consent(client_id, existing=True, confirm_empty_policy=False)
    assert response.status_code == 400


@pytest.mark.django_db(transaction=True)
def test_fields_protected_at_sign_in_never_reach_the_assistant(
    client, api_client, person
):
    open_tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    result = person.rows(open_tokens)
    assert result["isError"] is False
    assert "CANARY-42" in result["content"][0]["text"]

    tokens = obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        protected_field_ids=[person.secret.id],
        confirm_empty_policy=False,
    )
    result = person.rows(tokens)
    assert result["isError"] is False
    assert "Sara" in result["content"][0]["text"]
    assert "CANARY-42" not in result["content"][0]["text"]
    assert MCPProtectionLifecycleAudit.objects.filter(
        endpoint_id=tokens["endpoint_id"], event_type="POLICY_BECAME_NONEMPTY"
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_protected_fields_can_be_changed_per_connection(client, api_client, person):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    policy = person.api(
        "get", "mcp_protection_policy", endpoint_id=tokens["endpoint_id"]
    ).json()
    response = api_client.patch(
        reverse(
            "api:arabase:mcp_protection_policy",
            kwargs={"endpoint_id": tokens["endpoint_id"]},
        ),
        {
            "protected_field_ids": [person.secret.id],
            "expected_revision": policy["revision"],
            "confirm_remove_field_ids": [],
        },
        format="json",
        HTTP_AUTHORIZATION=f"JWT {person.jwt}",
        HTTP_IDEMPOTENCY_KEY="protect-secret",
    )
    assert response.status_code == 200, response.content
    result = person.rows(tokens)
    assert "Sara" in result["content"][0]["text"]
    assert "CANARY-42" not in result["content"][0]["text"]
    connections = person.api("get", "mcp_connections").json()["connections"]
    assert [c["protected_field_count"] for c in connections] == [1]


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("broken", ["missing", "blocked"])
def test_reading_is_refused_when_protection_is_unsure(
    client, api_client, person, broken
):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    policies = MCPProtectionPolicy.objects.filter(endpoint_id=tokens["endpoint_id"])
    if broken == "missing":
        policies.delete()
    else:
        policies.update(
            lifecycle_status=MCPProtectionLifecycleStatus.PROTECTION_BLOCKED,
            safe_reason_code=MCPProtectionSafeReason.POLICY_RELATION_INVALID,
        )
    result = person.rows(tokens)
    assert result["isError"] is True
    assert (
        json.loads(result["content"][0]["text"])["error"]["code"]
        == "PROTECTION_UNAVAILABLE"
    )


@pytest.mark.django_db
def test_signing_in_again_keeps_the_protected_fields(client, api_client, person):
    client_id = cimd_client(client)
    first = obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        client_id=client_id,
        protected_field_ids=[person.secret.id],
        confirm_empty_policy=False,
    )
    info = person.consent_info(client_id)
    assert info["workspaces"][0]["connection"] == {
        "allowed_tools": enabled_tool_names(),
        "protected_field_count": 1,
        "protected_fields": [
            {
                "id": person.secret.id,
                "name": "Secret",
                "table_name": person.table.name,
                "database_name": person.table.database.name,
            }
        ],
        "paused": False,
    }

    # What the page showed was not this connection, so nothing is changed.
    response = person.consent(client_id, tools=["list_tables"])
    assert response.status_code == 409
    assert response.json()["error"] == "ERROR_MCP_CONNECTION_CHANGED"
    assert MCPEndpoint.objects.get().allowed_tools == enabled_tool_names()

    second = obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        ["list_tables"],
        client_id=client_id,
        confirm_empty_policy=False,
    )
    assert second["endpoint_id"] == first["endpoint_id"]
    assert MCPEndpoint.objects.get().allowed_tools == ["list_tables"]
    policy = MCPProtectionPolicy.objects.get()
    assert [f.field_id for f in policy.protected_fields.all()] == [person.secret.id]


@pytest.mark.django_db
def test_a_connection_removed_meanwhile_is_not_made_without_its_protection(
    client, person
):
    response = person.consent(cimd_client(client), existing=True)
    assert response.status_code == 409
    assert not MCPEndpoint.objects.exists()


@pytest.mark.django_db
def test_fields_of_another_workspace_cannot_be_named(client, person, data_fixture):
    field = data_fixture.create_text_field()
    response = person.consent(cimd_client(client), protected_field_ids=[field.id])
    assert response.status_code == 400
    assert "protected_field_ids" in response.json()
    assert not MCPEndpoint.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_coming_back_to_a_workspace_restores_the_protection_on_approval(
    client, api_client, person, data_fixture
):
    data_fixture.create_user_workspace(
        workspace=person.workspace, user=data_fixture.create_user(), permissions="ADMIN"
    )
    client_id = cimd_client(client)
    tokens = obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        client_id=client_id,
        protected_field_ids=[person.secret.id],
    )
    CoreHandler().leave_workspace(person.user, person.workspace)
    assert _post(LIST, tokens["access_token"]).status_code == 401
    assert not RefreshToken.objects.exists()
    assert person.api("get", "mcp_connections").json()["connections"] == []

    WorkspaceUser.objects.create(
        user=person.user, workspace=person.workspace, permissions="ADMIN", order=1
    )
    connection = person.api("get", "mcp_connections").json()["connections"][0]
    assert connection["signed_out"] is True
    assert connection["lifecycle_status"] == MCPProtectionLifecycleStatus.SUSPENDED

    # The page says it is paused, and Allow alone doesn't turn it on again.
    shown = person.consent_info(client_id)["workspaces"][0]["connection"]
    assert shown["paused"] is True
    assert [field["name"] for field in shown["protected_fields"]] == ["Secret"]
    response = person.consent(client_id, existing=True)
    assert response.status_code == 409
    assert response.json()["error"] == "ERROR_MCP_CONNECTION_CHANGED"
    policy = MCPProtectionPolicy.objects.get()
    assert policy.lifecycle_status == MCPProtectionLifecycleStatus.SUSPENDED

    tokens = obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        client_id=client_id,
        confirm_resume=True,
    )
    result = person.rows(tokens)
    assert "Sara" in result["content"][0]["text"]
    assert "CANARY-42" not in result["content"][0]["text"]
    assert MCPEndpoint.objects.get().key is None


@pytest.mark.django_db
def test_a_connection_that_needs_review_is_not_renewed(
    client, api_client, person, data_fixture
):
    from jadawel.core.trash.handler import TrashHandler

    client_id = cimd_client(client)
    obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        client_id=client_id,
        protected_field_ids=[person.secret.id],
    )
    TrashHandler.trash(
        person.user, person.workspace, person.table.database, person.secret
    )
    response = person.consent(client_id, existing=True, confirm_resume=True)
    assert response.status_code == 409
    assert response.json()["error"] == "ERROR_MCP_CONNECTION_NEEDS_REVIEW"


@pytest.mark.django_db
def test_a_field_the_person_cannot_see_is_not_named(client, api_client, person):
    from arabase.api.mcp_protection import views

    client_id = cimd_client(client)
    obtain_tokens(
        client,
        api_client,
        person.jwt,
        person.workspace,
        client_id=client_id,
        protected_field_ids=[person.secret.id],
    )
    with patch.object(views, "_may_display_field_metadata", return_value=False):
        shown = person.consent_info(client_id)["workspaces"][0]["connection"]
    assert shown["protected_fields"] == [
        {
            "id": person.secret.id,
            "name": None,
            "table_name": None,
            "database_name": None,
        }
    ]


@pytest.mark.django_db
def test_staff_signed_in_as_someone_else_cannot_let_an_app_in(
    client, person, data_fixture
):
    staff = data_fixture.create_user(is_staff=True)
    client_id = cimd_client(client)
    own_jwt = person.jwt
    person.jwt = generate_session_tokens_for_user(
        person.user, impersonated_by_user_id=staff.id
    )["access_token"]
    assert person.consent_info(client_id)["error"] == "ERROR_MCP_CONSENT_IMPERSONATED"
    response = person.consent(client_id)
    assert response.status_code == 403
    assert response.json()["error"] == "ERROR_MCP_CONSENT_IMPERSONATED"
    assert not MCPEndpoint.objects.exists()

    person.jwt = own_jwt
    assert person.consent(client_id).status_code == 200


@pytest.mark.django_db
def test_reactivating_in_settings_never_gives_a_connection_a_key(
    client, api_client, person
):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    policy = MCPProtectionPolicy.objects.get()
    policy.lifecycle_status = MCPProtectionLifecycleStatus.SUSPENDED
    policy.safe_reason_code = MCPProtectionSafeReason.USER_INACTIVE
    policy.save()
    response = person.api(
        "post",
        "mcp_protection_policy",
        {"expected_revision": policy.revision},
        endpoint_id=tokens["endpoint_id"],
    )
    assert response.status_code == 200, response.content
    assert MCPEndpoint.objects.get().key is None
    assert not AccessToken.objects.filter(user=person.user).exists()


@pytest.mark.django_db
def test_consent_needs_more_than_a_browser_session(client, api_client, person):
    query = authorize_query(cimd_client(client), pkce_pair()[1])
    api_client.force_login(person.user)
    api_client.cookies["jwt_token"] = person.jwt
    response = api_client.post(
        reverse(CONSENT), consent_payload(query, person.workspace), format="json"
    )
    assert response.status_code == 401
    assert not MCPEndpoint.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_changing_tools_applies_to_the_next_call(client, api_client, person):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    response = person.api(
        "patch",
        "mcp_connection",
        {"allowed_tools": ["list_databases"]},
        connection_id=tokens["endpoint_id"],
    )
    assert response.status_code == 200, response.content
    assert response.json()["allowed_tools"] == ["list_databases"]
    assert response.json()["signed_out"] is False
    result = person.rows(tokens)
    assert "MCP_TOOL_NOT_FOUND" in result["content"][0]["text"]

    for tools in ([], ["nope"], ["create_database"], ["list_tables", "list_tables"]):
        response = person.api(
            "patch",
            "mcp_connection",
            {"allowed_tools": tools},
            connection_id=tokens["endpoint_id"],
        )
        assert response.status_code == 400
    assert MCPEndpoint.objects.get().allowed_tools == ["list_databases"]


@pytest.mark.django_db
def test_someone_elses_connection_cannot_be_seen_or_changed(
    client, api_client, person, data_fixture
):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    other, person.jwt = data_fixture.create_user_and_token()
    data_fixture.create_user_workspace(
        workspace=person.workspace, user=other, permissions="ADMIN"
    )
    assert person.api("get", "mcp_connections").json()["connections"] == []
    kwargs = {"connection_id": tokens["endpoint_id"]}
    body = {"allowed_tools": ["list_tables"]}
    assert person.api("patch", "mcp_connection", body, **kwargs).status_code == 404
    assert person.api("delete", "mcp_connection", **kwargs).status_code == 404
    response = person.api(
        "get", "mcp_protection_policy", endpoint_id=tokens["endpoint_id"]
    )
    assert response.status_code == 404
    assert MCPEndpoint.objects.exists()


@pytest.mark.django_db
def test_connections_and_key_endpoints_are_managed_apart(
    client, api_client, person, data_fixture
):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    key_endpoint = data_fixture.create_mcp_endpoint(
        user=person.user, workspace=person.workspace
    )
    auth = {"HTTP_AUTHORIZATION": f"JWT {person.jwt}"}
    listed = api_client.get(reverse("api:mcp:list_endpoints"), **auth).json()
    assert [endpoint["id"] for endpoint in listed] == [key_endpoint.id]
    url = reverse("api:mcp:endpoint", kwargs={"endpoint_id": tokens["endpoint_id"]})
    assert api_client.get(url, **auth).status_code == 404
    assert api_client.delete(url, **auth).status_code == 404
    response = person.api("delete", "mcp_connection", connection_id=key_endpoint.id)
    assert response.status_code == 404


@pytest.mark.django_db
def test_connecting_and_disconnecting_is_audited_without_secrets(
    client, api_client, person
):
    actions = []

    def record(sender, action_type, action_params, **kwargs):
        actions.append((action_type.type, action_params))

    action_done.connect(record)
    try:
        tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
        person.api("delete", "mcp_connection", connection_id=tokens["endpoint_id"])
    finally:
        action_done.disconnect(record)
    assert [type for type, _ in actions] == [
        "connect_mcp_client",
        "disconnect_mcp_client",
    ]
    stored = json.dumps([params for _, params in actions])
    assert tokens["access_token"] not in stored
    assert tokens["refresh_token"] not in stored


@pytest.mark.django_db
def test_an_app_given_the_old_address_gets_nothing_new(
    client, api_client, person, data_fixture
):
    endpoint = data_fixture.create_mcp_endpoint(
        user=person.user, workspace=person.workspace, name="Old one"
    )
    client_id = cimd_client(client)
    query = authorize_query(client_id, pkce_pair()[1]).replace(
        "%2Fmcp", f"%2Fmcp%2F{endpoint.key}%2Fsse"
    )
    auth = {"HTTP_AUTHORIZATION": f"JWT {person.jwt}"}
    info = api_client.get(reverse(CONSENT), {"query": query}, **auth).json()
    assert info["workspaces"] == []
    assert info["legacy_endpoint"] == {
        "name": "Old one",
        "workspace_name": person.workspace.name,
    }
    response = api_client.post(
        reverse(CONSENT), {"query": query, "allow": True}, format="json", **auth
    )
    assert response.status_code == 200, response.content
    assert "code=" in response.json()["redirect_url"]
    assert MCPEndpoint.objects.get().id == endpoint.id

    _, other_jwt = data_fixture.create_user_and_token()
    response = api_client.get(
        reverse(CONSENT), {"query": query}, HTTP_AUTHORIZATION=f"JWT {other_jwt}"
    )
    assert response.status_code == 400
    assert response.json()["error"] == "legacy_endpoint_not_found"


@pytest.mark.django_db(transaction=True)
def test_the_token_of_an_old_address_is_useless_on_the_shared_one(data_fixture, person):
    from datetime import timedelta

    from django.utils import timezone

    from oauth2_provider.models import Application

    endpoint = data_fixture.create_mcp_endpoint(
        user=person.user, workspace=person.workspace
    )
    AccessToken.objects.create(
        user=person.user,
        application=Application.objects.create(client_id="app"),
        token="old-address-token",
        scope=f"mcp endpoint:{endpoint.id}",
        expires=timezone.now() + timedelta(hours=1),
        resource=[settings.MCP_RESOURCE_URL],
    )
    assert _post(LIST, "old-address-token").status_code == 401


@pytest.mark.django_db(transaction=True)
def test_page_tools_work_over_the_new_sign_in(client, api_client, person):
    tokens = obtain_tokens(client, api_client, person.jwt, person.workspace)
    response = _post(
        _call(
            "create_page_view",
            {
                "table_id": person.table.id,
                "name": "Report",
                "html": "<!doctype html><html><body>Hi</body></html>",
            },
        ),
        tokens["access_token"],
    )
    result = response.json()["result"]
    assert result["isError"] is False, result
    response = _post(
        _call("list_page_views", {"table_id": person.table.id}), tokens["access_token"]
    )
    assert "Report" in response.json()["result"]["content"][0]["text"]


def test_every_tool_is_described_for_the_person_who_chooses():
    from arabase.mcp.tool_catalog import MCP_TOOL_CATALOG, TOOL_GROUPS
    from jadawel.core.mcp.registries import mcp_tool_registry

    for tool in mcp_tool_registry.get_all():
        assert tool.type in MCP_TOOL_CATALOG, f"Describe {tool.type} in tool_catalog.py"
        assert tool.group in TOOL_GROUPS
    writes = {t.type for t in mcp_tool_registry.get_all() if not t.read_only}
    assert {"create_rows", "update_rows", "delete_rows", "update_page_view"} <= writes
