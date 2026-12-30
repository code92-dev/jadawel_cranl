"""An assistant connecting the way Labib and other apps do: the official MCP client,
over HTTP, against the whole ASGI application."""

import asyncio
import base64
import copy
import json
import socket
import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

from jadawel.core.mcp.models import MCPEndpoint

REDIRECT_URI = "http://127.0.0.1:33418/callback"


class MemoryStorage(TokenStorage):
    def __init__(self):
        self.tokens = None
        self.client_info = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client_info

    async def set_client_info(self, client_info):
        self.client_info = client_info


@pytest.fixture
def live_url(settings, transactional_db):
    from jadawel.config.asgi import application

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    settings.PUBLIC_BACKEND_URL = url
    settings.MCP_AUTHORIZATION_SERVER_URL = url
    settings.MCP_RESOURCE_URL = f"{url}/mcp"
    settings.OAUTH2_PROVIDER = {
        **copy.deepcopy(settings.OAUTH2_PROVIDER),
        "OIDC_ISS_ENDPOINT": url,
        "OAUTH2_PROTECTED_RESOURCE_IDENTIFIER": f"{url}/mcp",
        "OAUTH2_PROTECTED_RESOURCE_AUTHORIZATION_SERVERS": [url],
    }
    server = uvicorn.Server(
        uvicorn.Config(application, lifespan="off", log_level="warning")
    )
    thread = threading.Thread(target=server.run, args=([listener],), daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    yield url
    server.should_exit = True
    thread.join(timeout=20)


class Person:
    """Someone at the browser: signs in and answers the consent page."""

    def __init__(self, url, user, workspace, tools, allow=True):
        self.url = url
        self.user = user
        self.workspace = workspace
        self.tools = tools
        self.allow = allow
        self.asked = 0
        self.headers = {}

    async def open(self, authorize_url):
        self.asked += 1
        async with httpx.AsyncClient() as browser:
            response = await browser.get(authorize_url)
            assert response.status_code == 302
            page = urlparse(response.headers["location"])
            assert page.path.startswith("/mcp-authorize/")
            encoded = page.path.removeprefix("/mcp-authorize/")
            query = base64.urlsafe_b64decode(
                encoded + "=" * (-len(encoded) % 4)
            ).decode()

            response = await browser.post(
                f"{self.url}/api/user/token-auth/",
                json={"email": self.user.email, "password": "password"},
            )
            assert response.status_code == 200, response.text
            self.headers = {"Authorization": f"JWT {response.json()['access_token']}"}

            consent_url = f"{self.url}/api/arabase/mcp/oauth/consent/"
            response = await browser.get(
                consent_url, params={"query": query}, headers=self.headers
            )
            assert response.status_code == 200, response.text
            assert response.json()["client_name"] == "Labib"
            response = await browser.post(
                consent_url,
                json={
                    "query": query,
                    "allow": self.allow,
                    "workspace_id": self.workspace.id,
                    "tools": self.tools,
                    "protected_field_ids": [],
                    "confirm_empty_policy": True,
                },
                headers=self.headers,
            )
            assert response.status_code == 200, response.text
            redirect = response.json()["redirect_url"]
            assert redirect.startswith(f"{REDIRECT_URI}?")
            self.answer = parse_qs(urlparse(redirect).query)

    async def callback(self):
        return self.answer["code"][0], self.answer["state"][0]


def _provider(url, storage, person):
    return OAuthClientProvider(
        server_url=f"{url}/mcp",
        client_metadata=OAuthClientMetadata(
            client_name="Labib",
            redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
        ),
        storage=storage,
        redirect_handler=person.open,
        callback_handler=person.callback,
    )


async def _use(url, provider, work):
    async with (
        httpx.AsyncClient(auth=provider, timeout=30) as http,
        streamable_http_client(f"{url}/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await work(session)


def test_official_client_signs_in_works_refreshes_and_is_disconnected(
    live_url, data_fixture
):
    user = data_fixture.create_user(password="password")
    workspace = data_fixture.create_workspace(user=user)
    database = data_fixture.create_database_application(
        workspace=workspace, name="المبيعات"
    )
    other_database = data_fixture.create_database_application(user=user)
    storage = MemoryStorage()
    person = Person(live_url, user, workspace, ["list_databases", "list_tables"])

    async def work(session):
        tools = {tool.name for tool in (await session.list_tools()).tools}
        result = await session.call_tool("list_databases", {})
        refused = await session.call_tool("list_table_rows", {"table_id": 1})
        return tools, result, refused

    async def scenario():
        provider = _provider(live_url, storage, person)
        tools, result, refused = await _use(live_url, provider, work)
        assert tools == {"list_databases", "list_tables"}
        assert result.isError is False
        assert [item["id"] for item in json.loads(result.content[0].text)] == [
            database.id
        ]
        assert other_database.id != database.id
        assert refused.isError is True
        assert "MCP_TOOL_NOT_FOUND" in refused.content[0].text
        assert person.asked == 1

        # The access token ran out, so the client refreshes without asking again.
        first = storage.tokens
        provider.context.token_expiry_time = time.time() - 1
        await _use(live_url, provider, work)
        assert person.asked == 1
        assert storage.tokens.access_token != first.access_token
        assert storage.tokens.refresh_token != first.refresh_token

        async with httpx.AsyncClient(headers=person.headers) as browser:
            url = f"{live_url}/api/arabase/mcp/connections/"
            connections = (await browser.get(url)).json()["connections"]
            assert [c["client_name"] for c in connections] == ["Labib"]
            response = await browser.delete(f"{url}{connections[0]['id']}/")
            assert response.status_code == 204

            headers = {"Accept": "application/json, text/event-stream"}
            response = await browser.post(
                f"{live_url}/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={
                    **headers,
                    "Authorization": f"Bearer {storage.tokens.access_token}",
                },
            )
            assert response.status_code == 401
            response = await browser.post(
                f"{live_url}/oauth/token/",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": storage.tokens.refresh_token,
                    "client_id": storage.client_info.client_id,
                },
            )
            assert response.status_code == 400
            assert response.json()["error"] == "invalid_grant"

        # Using it again takes a new approval.
        await _use(live_url, _provider(live_url, storage, person), work)
        assert person.asked == 2

    asyncio.run(scenario())
    assert MCPEndpoint.objects.get().key is None
