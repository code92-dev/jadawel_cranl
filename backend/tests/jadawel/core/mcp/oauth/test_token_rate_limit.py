from django.test import override_settings

import pytest
from freezegun import freeze_time

from jadawel.throttling.types import RateLimit
from tests.jadawel.core.mcp.oauth.helpers import obtain_tokens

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


@pytest.mark.django_db
@override_settings(JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=LIMITS)
def test_failures_with_a_known_token_count_against_that_token(
    client, api_client, data_fixture
):
    user, jwt = data_fixture.create_user_and_token()
    workspace = data_fixture.create_workspace(user=user)
    first = obtain_tokens(client, api_client, jwt, workspace)
    second = obtain_tokens(client, api_client, jwt, workspace)

    def refresh(tokens, client_id, ip):
        return client.post(
            "/oauth/token/",
            {
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": client_id,
            },
            HTTP_X_FORWARDED_FOR=ip,
        ).status_code

    # Another IP doesn't help someone who tries a token of another app.
    assert refresh(first, second["client_id"], "1.1.1.1") in (400, 401)
    assert refresh(first, second["client_id"], "2.2.2.2") in (400, 401)
    assert refresh(first, second["client_id"], "3.3.3.3") == 429
    assert refresh(second, second["client_id"], "3.3.3.3") == 200
