import base64
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import quote

from django.test import override_settings
from django.utils import timezone

import pytest
from freezegun import freeze_time
from oauth2_provider.models import Application

from jadawel.throttling.types import RateLimit
from tests.jadawel.core.mcp.oauth.helpers import obtain_tokens

FETCH = "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download"
LIMITS = (RateLimit(period_in_seconds=60, number_of_calls=2),)


def _token_request(client, ip):
    return client.post(
        "/oauth/token/",
        {"grant_type": "authorization_code", "code": "nope", "client_id": "x"},
        HTTP_X_FORWARDED_FOR=ip,
    )


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_token_endpoint_is_rate_limited_per_ip(client):
    with freeze_time("2026-01-01 12:00:00"):
        assert _token_request(client, "1.1.1.1").status_code != 429
        assert _token_request(client, "1.1.1.1").status_code != 429
        limited = _token_request(client, "1.1.1.1")
        other_ip = _token_request(client, "2.2.2.2")

    assert limited.status_code == 429
    assert limited.json()["error"] == "slow_down"
    assert int(limited["Retry-After"]) > 0
    assert other_ip.status_code != 429


def _authorize_request(client, ip):
    return client.get("/oauth/authorize/?client_id=x", HTTP_X_FORWARDED_FOR=ip)


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_AUTHORIZE_RATE_LIMITS=LIMITS)
def test_authorize_endpoint_is_rate_limited_per_ip(client):
    with freeze_time("2026-01-01 12:00:00"):
        assert _authorize_request(client, "1.1.1.1").status_code != 429
        assert _authorize_request(client, "1.1.1.1").status_code != 429
        limited = _authorize_request(client, "1.1.1.1")
        other_ip = _authorize_request(client, "2.2.2.2")

    assert limited.status_code == 429
    assert limited.json()["error"] == "slow_down"
    assert int(limited["Retry-After"]) > 0
    assert other_ip.status_code != 429


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_AUTHORIZE_RATE_LIMITS=LIMITS)
def test_consent_api_is_rate_limited_per_user(api_client, data_fixture):
    from django.urls import reverse

    def consent(jwt, ip):
        return api_client.get(
            reverse("api:arabase:mcp_oauth_consent"),
            {"query": "client_id=x"},
            HTTP_AUTHORIZATION=f"JWT {jwt}",
            HTTP_X_FORWARDED_FOR=ip,
        )

    with freeze_time("2026-01-01 12:00:00"):
        # Made inside the frozen time, so the JWTs aren't issued in the future.
        _, token = data_fixture.create_user_and_token()
        _, other_token = data_fixture.create_user_and_token()
        assert consent(token, "1.1.1.1").status_code != 429
        assert consent(token, "2.2.2.2").status_code != 429
        # Another IP doesn't help: the limit is per user.
        limited = consent(token, "3.3.3.3")
        other_user = consent(other_token, "1.1.1.1")

    assert limited.status_code == 429
    assert other_user.status_code != 429


def _revoke_request(client, ip):
    return client.post(
        "/oauth/revoke_token/",
        {"token": "nope", "client_id": "https://evil.example/client.json"},
        HTTP_X_FORWARDED_FOR=ip,
    )


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_revoke_endpoint_is_rate_limited_per_ip(client):
    with freeze_time("2026-01-01 12:00:00"):
        assert _revoke_request(client, "1.1.1.1").status_code != 429
        assert _revoke_request(client, "1.1.1.1").status_code != 429
        limited = _revoke_request(client, "1.1.1.1")
        other_ip = _revoke_request(client, "2.2.2.2")

    assert limited.status_code == 429
    assert limited.json()["error"] == "slow_down"
    assert other_ip.status_code != 429


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_successful_token_calls_do_not_count(client, api_client, data_fixture):
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    tokens = obtain_tokens(client, api_client, jwt, workspace)

    refresh_token = tokens["refresh_token"]
    for _ in range(3):
        response = client.post(
            "/oauth/token/",
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": tokens["client_id"],
            },
        )
        assert response.status_code == 200, response.content
        refresh_token = response.json()["refresh_token"]

    # The two failed calls still use up the limit.
    assert _token_request(client, "127.0.0.1").status_code != 429
    assert _token_request(client, "127.0.0.1").status_code != 429
    assert _token_request(client, "127.0.0.1").status_code == 429


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_failures_of_others_do_not_stop_a_valid_token(client, api_client, data_fixture):
    # Behind a proxy that isn't trusted every caller seems to have the same IP.
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    for _ in range(3):
        limited = _token_request(client, "10.0.0.1")
    assert limited.status_code == 429

    # The code exchange in here, and then a refresh and a revocation.
    tokens = obtain_tokens(client, api_client, jwt, workspace)
    for _ in range(3):
        assert _revoke_request(client, "127.0.0.1").status_code in (200, 401, 429)
    refreshed = client.post(
        "/oauth/token/",
        {
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "client_id": tokens["client_id"],
        },
        HTTP_X_FORWARDED_FOR="10.0.0.1",
    )
    assert refreshed.status_code == 200, refreshed.content
    revoked = client.post(
        "/oauth/revoke_token/",
        {
            "token": refreshed.json()["refresh_token"],
            "client_id": tokens["client_id"],
        },
    )
    assert revoked.status_code == 200


def _refresh(client, refresh_token, client_id, ip, **headers):
    return client.post(
        "/oauth/token/",
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        },
        HTTP_X_FORWARDED_FOR=ip,
        **headers,
    )


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_failures_with_a_known_token_count_against_that_token(
    client, api_client, data_fixture
):
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    first = obtain_tokens(client, api_client, jwt, workspace)
    second = obtain_tokens(client, api_client, jwt, workspace)

    def refresh(tokens, ip):
        return _refresh(client, tokens["refresh_token"], tokens["client_id"], ip)

    assert refresh(first, "1.1.1.1").status_code == 200
    # Another IP doesn't help someone who tries a used token again.
    assert refresh(first, "1.1.1.1").status_code == 400
    assert refresh(first, "2.2.2.2").status_code == 400
    assert refresh(first, "3.3.3.3").status_code == 429
    assert refresh(second, "3.3.3.3").status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/oauth/token/", "/oauth/revoke_token/"])
@pytest.mark.parametrize("where", ["body", "basic"])
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_a_token_sent_for_another_app_counts_per_ip(
    client, api_client, data_fixture, path, where
):
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    used = [obtain_tokens(client, api_client, jwt, workspace) for _ in range(3)]

    def send(tokens, client_id):
        body = {
            "grant_type": "refresh_token",
            "refresh_token": tokens["refresh_token"],
            "token": tokens["refresh_token"],
            "client_id": tokens["client_id"] if where == "basic" else client_id,
        }
        headers = {}
        if where == "basic":
            credentials = f"{quote(client_id, safe='')}:x".encode()
            basic = base64.b64encode(credentials).decode()
            headers["HTTP_AUTHORIZATION"] = f"Basic {basic}"
        return client.post(path, body, HTTP_X_FORWARDED_FOR="9.9.9.9", **headers)

    with patch(FETCH) as fetch:
        codes = [
            send(tokens, f"https://host{index}.example/client.json").status_code
            for index, tokens in enumerate(used)
        ]
    fetch.assert_not_called()
    assert codes[0] in (400, 401)
    assert codes[1] in (400, 401)
    assert codes[2] == 429
    # Trying them that way took nothing from the app the token belongs to.
    for _ in range(2):
        refreshed = _refresh(
            client, used[0]["refresh_token"], used[0]["client_id"], "9.9.9.9"
        )
        assert refreshed.status_code == 200, refreshed.content
        used[0] = {**used[0], **refreshed.json()}


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=())
def test_token_and_revoke_never_fetch_a_document(client, api_client, data_fixture):
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    tokens = obtain_tokens(client, api_client, jwt, workspace)
    # A known app whose document is due to be read again still works without that.
    Application.objects.update(cimd_expires_at=timezone.now() - timedelta(days=1))
    with patch(FETCH) as fetch:
        assert _token_request(client, "1.1.1.1").status_code == 401
        unknown = "https://unknown.example/client.json"
        assert _refresh(client, "nope", unknown, "1.1.1.1").status_code == 401
        assert _revoke_request(client, "1.1.1.1").status_code == 401
        refreshed = _refresh(
            client, tokens["refresh_token"], tokens["client_id"], "1.1.1.1"
        )
        assert refreshed.status_code == 200, refreshed.content
        revoked = client.post(
            "/oauth/revoke_token/",
            {
                "token": refreshed.json()["refresh_token"],
                "client_id": tokens["client_id"],
            },
        )
        assert revoked.status_code == 200
    fetch.assert_not_called()
    assert not Application.objects.filter(client_id=unknown).exists()
