"""
`/mcp` is served next to Django, so nothing renews its database connection between
requests. After a restart of the database, every SSE connection used to fail with
"connection already closed" until the site was restarted as well.
"""

import asyncio

from django.db import connection

import pytest
from asgiref.sync import async_to_sync, sync_to_async

from jadawel.core.mcp import JadawelMCPServer, current_key


def _lose_connection():
    """What a restart of the database leaves behind: an object that looks connected."""

    connection.ensure_connection()
    connection.connection.close()


@pytest.fixture
def endpoint_key(data_fixture):
    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    endpoint = data_fixture.create_mcp_endpoint(user=user, workspace=workspace)
    return endpoint.key


async def _open_sse(key):
    """
    Opens an SSE connection, hangs up, and returns what the server sent. The timeout
    is there because the handler used to wait forever after the client was gone.
    """

    sent = []

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    path = f"/mcp/{key}/sse"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }
    app = JadawelMCPServer().sse_app()
    await asyncio.wait_for(app(scope, receive, send), timeout=20)
    return sent


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("known_key,status", [(True, 200), (False, 401)])
def test_sse_connects_after_the_database_restarted(endpoint_key, known_key, status):
    async def inner():
        await sync_to_async(_lose_connection)()
        return await _open_sse(endpoint_key if known_key else "unknown")

    sent = async_to_sync(inner)()

    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == status


@pytest.mark.django_db(transaction=True)
def test_open_session_keeps_working_after_the_database_restarted(endpoint_key):
    """One long SSE session: the connection is lost between two of its messages."""

    async def inner():
        server = JadawelMCPServer()
        token = current_key.set(endpoint_key)
        try:
            before = await server.list_tools()
            await sync_to_async(_lose_connection)()
            after = await server.list_tools()
            await sync_to_async(_lose_connection)()
            result = await server.call_tool("list_databases", {})
        finally:
            current_key.reset(token)
        return before, after, result

    before, after, result = async_to_sync(inner)()

    assert before
    assert [tool.name for tool in after] == [tool.name for tool in before]
    assert not getattr(result, "isError", False)
