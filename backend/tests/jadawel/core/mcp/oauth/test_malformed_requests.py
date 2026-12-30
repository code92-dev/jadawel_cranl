"""Anonymous callers can send anything. None of it may end in a server error."""

import base64
import json
from urllib.parse import quote, urlencode

from django.test import override_settings
from django.urls import reverse

import pytest

from tests.jadawel.core.mcp.oauth.helpers import (
    REDIRECT_URI,
    authorize_query,
    cimd_client,
    pkce_pair,
)

BAD_ADDRESSES = [
    "http://127.0.0.1:99999999/callback",
    "http://[::1/callback",
    "https://[::1",
    "https://client.example:port/cb",
    "https://client.example/\x00",
]


@pytest.fixture(autouse=True)
def no_limits():
    with override_settings(
        JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS=(),
        JADAWEL_MCP_OAUTH_AUTHORIZE_RATE_LIMITS=(),
        JADAWEL_MCP_OAUTH_REGISTRATION_RATE_LIMITS=(),
    ):
        yield


def _authorize_queries(client):
    client_id = cimd_client(client)
    query = authorize_query(client_id, pkce_pair()[1])
    yield query.replace("state=s1", "state=a%00")
    yield query.replace("state=s1", "state=%ff%fe")
    yield query.replace("state=s1", "state=%ED%A0%80")
    yield "client_id=%ff%fe&x=%zz"
    yield "client_id=%00"
    yield f"client_id={quote('https://[::1')}"
    yield f"client_id={quote('https://client.example:99999999/a.json')}"
    yield query + "&resource=" + quote("http://[::1/mcp")
    for address in BAD_ADDRESSES:
        yield query.replace(quote(REDIRECT_URI, safe=""), quote(address, safe=""))


@pytest.mark.django_db
def test_authorize_answers_malformed_requests(client, api_client, data_fixture):
    _, jwt = data_fixture.create_user_and_token()
    for query in _authorize_queries(client):
        response = client.get(f"/oauth/authorize/?{query}")
        assert response.status_code == 302, query
        consent = api_client.get(
            reverse("api:arabase:mcp_oauth_consent"),
            {"query": query},
            HTTP_AUTHORIZATION=f"JWT {jwt}",
        )
        if "error=" in response["Location"]:
            assert consent.status_code == 400, query
        else:
            # Unusual, but nothing that can't be stored or sent back.
            assert consent.status_code == 200, query


@pytest.mark.django_db
def test_authorize_refuses_what_cannot_be_stored(client):
    query = authorize_query(cimd_client(client), pkce_pair()[1])
    response = client.get(
        "/oauth/authorize/?" + query.replace("state=s1", "state=a%00")
    )
    assert response["Location"].endswith("/mcp-authorize?error=invalid_request")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "metadata",
    [
        *({"redirect_uris": [address]} for address in BAD_ADDRESSES),
        {"client_name": "a\x00b", "redirect_uris": [REDIRECT_URI]},
        {"client_name": "\ud800", "redirect_uris": [REDIRECT_URI]},
        {"client_name": "a" * 300, "redirect_uris": [REDIRECT_URI]},
        {"redirect_uris": [REDIRECT_URI], "x": {"deep": ["\x00"]}},
        [],
    ],
)
def test_registration_answers_malformed_requests(client, metadata):
    response = client.post(
        "/oauth/register/", json.dumps(metadata), content_type="application/json"
    )
    assert response.status_code == 400, response.content


@pytest.mark.django_db
@pytest.mark.parametrize("body", [b"\xff\xfe", b"[" * 16000, b'{"a":' * 3000])
def test_registration_answers_broken_json(client, body):
    response = client.post("/oauth/register/", body, content_type="application/json")
    assert response.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/oauth/token/", "/oauth/revoke_token/"])
def test_token_and_revoke_answer_malformed_requests(client, path):
    form = {
        "grant_type": "authorization_code",
        "code": "nope",
        "token": "nope",
        "client_id": "x",
        "redirect_uri": REDIRECT_URI,
        "code_verifier": "v" * 50,
    }
    bodies = [
        urlencode({**form, name: value})
        for name in form
        for value in ("a\x00", "https://[::1", "http://127.0.0.1:99999999/")
    ]
    bodies += [
        urlencode({**form, "resource": "http://[::1"}),
        urlencode({**form, "grant_type": "refresh_token", "refresh_token": "\x00"}),
        urlencode(form) + "&x=%zz",
        urlencode(form) + "&x=%ff%fe",
        urlencode(form) + "&x=%ED%A0%80",
        "\xff\xfe",
    ]
    for body in bodies:
        response = client.post(
            path, body, content_type="application/x-www-form-urlencoded"
        )
        assert response.status_code in (200, 400, 401), body
        if "%00" in body:
            assert response.status_code == 400, body
            assert response.json()["error"] == "invalid_request"
    assert client.post(path + "?x=%zz", form).status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/oauth/token/", "/oauth/revoke_token/"])
@pytest.mark.parametrize(
    "credentials",
    [
        b"https%3A//%5B%3A%3A1:x",
        b"https%3A//client.example%3A99999999/a.json:x",
        b"a%00:x",
        b"no colon",
        b"\xff\xfe:x",
        None,
    ],
)
def test_token_and_revoke_answer_a_malformed_basic_header(client, path, credentials):
    header = "é" if credentials is None else base64.b64encode(credentials).decode()
    form = {"grant_type": "refresh_token", "refresh_token": "x", "token": "x"}
    response = client.post(path, form, HTTP_AUTHORIZATION=f"Basic {header}")
    assert response.status_code == 400, response.content
    assert response.json()["error"] == "invalid_request"


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/oauth/token/", "/oauth/revoke_token/"])
@pytest.mark.parametrize("encoding", ["nope", "utf-16", "a\x00"])
def test_the_form_cannot_choose_how_basic_is_read(client, path, encoding):
    header = base64.b64encode(b"some-client:x").decode()
    form = {"grant_type": "refresh_token", "refresh_token": "x", "token": "x"}
    response = client.post(
        path, {**form, "encoding": encoding}, HTTP_AUTHORIZATION=f"Basic {header}"
    )
    assert response.status_code in (400, 401), response.content
