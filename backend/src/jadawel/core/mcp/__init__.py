import contextvars
import json
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from django.db import connections

from asgiref.sync import ThreadSensitiveContext, sync_to_async
from loguru import logger

from jadawel.core.mcp.errors import (
    SAFE_MCP_ERROR_MESSAGES,
    MCPErrorCode,
    SafeMCPToolError,
)
from jadawel.core.mcp.sse import DjangoChannelsSseServerTransport

if TYPE_CHECKING:
    from mcp.types import Tool
    from starlette.applications import Starlette

    from jadawel.core.mcp.models import MCPEndpoint

current_key: contextvars.ContextVar[str] = contextvars.ContextVar("current_key")
# Set by `/mcp` to the endpoint its bearer resolved to, membership already checked for
# this request. Takes precedence over `current_key`, which the SSE transport uses.
current_endpoint: contextvars.ContextVar["MCPEndpoint | None"] = contextvars.ContextVar(
    "current_endpoint", default=None
)


def _is_sse_disconnect_teardown_error(exc: BaseException) -> bool:
    """
    True if `exc` is only the benign "response already completed" RuntimeError
    raised while the SSE stream tears down on client disconnect. anyio wraps
    child-task errors in an ExceptionGroup, so unwrap before checking.
    """

    if isinstance(exc, BaseExceptionGroup):
        return all(_is_sse_disconnect_teardown_error(e) for e in exc.exceptions)
    return isinstance(exc, RuntimeError) and "already completed" in str(exc)


def _close_old_connections():
    """
    Django's `close_old_connections`, except that a connection in the middle of a
    transaction is left alone: the transaction belongs to someone else.
    """

    for connection in connections.all(initialized_only=True):
        if not connection.in_atomic_block:
            connection.close_if_unusable_or_obsolete()


@asynccontextmanager
async def _fresh_db_connection():
    """
    Does for one piece of MCP work what Django does around each request: drop the
    thread's database connection when it is too old or broken. `/mcp` is served next
    to Django, and all SSE sessions of a process share one thread, so without this a
    restart of the database leaves every SSE connection failing with "connection
    already closed" until the process itself is restarted.
    """

    await sync_to_async(_close_old_connections)()
    try:
        yield
    finally:
        await sync_to_async(_close_old_connections)()


def _safe_tool_error(code: MCPErrorCode, *, retryable: bool, correlation_id: UUID):
    from mcp.types import CallToolResult, TextContent

    payload = {
        "error": {
            "code": code,
            "correlation_id": str(correlation_id),
            "message": SAFE_MCP_ERROR_MESSAGES[code],
            "retryable": retryable,
        }
    }
    return CallToolResult(
        content=[
            TextContent(
                type="text",
                text=json.dumps(payload, separators=(",", ":"), sort_keys=True),
            )
        ],
        isError=True,
    )


class JadawelMCPServer:
    """
    This class is inspired by FastMCP
    (https://github.com/modelcontextprotocol/python-sdk/blob/main/src/mcp/server/fastmcp/server.py)
    but modified to work better in combination with Django Rest Framework that Jadawel
    uses.

    The MCP server can be tested with tools like:

    SERVER_PORT=3001 npx @modelcontextprotocol/inspector
    npx @wong2/mcp-cli --sse URL
    """

    def __init__(self):
        from mcp.server.lowlevel.server import Server
        from mcp.server.lowlevel.server import lifespan as default_lifespan

        self._mcp_server = Server(
            name="Jadawel MCP",
            instructions="Handles all the actions, operations, mutations, and tools "
            "related to Jadawel.",
            lifespan=default_lifespan,
        )

        self._setup_handlers()

    def _setup_handlers(self):
        self._mcp_server.list_tools()(self.list_tools)
        # The SDK's JSON Schema validator formats the rejected input value into
        # its caller-visible error before our handler runs. Validate with each
        # tool's Pydantic schema inside ``call_tool`` instead, where every
        # exception is converted to a fixed, content-blind protocol error.
        self._mcp_server.call_tool(validate_input=False)(self.call_tool)

        # Return an empty list because there are no resources, prompts, and
        # resource_templates in Jadawel.
        self._mcp_server.list_resources()(self.return_empty)
        self._mcp_server.list_prompts()(self.return_empty)
        self._mcp_server.list_resource_templates()(self.return_empty)

    async def return_empty(self) -> list:
        """
        Placeholder so that the server always responds with an empty list when certain
        resources are requested.
        """

        return []

    async def get_endpoint(self):
        from jadawel.core.mcp.models import MCPEndpoint
        from jadawel.core.subjects import UserSubjectType

        endpoint = current_endpoint.get()
        if endpoint is not None:
            return endpoint
        key = current_key.get()
        try:
            endpoint = await MCPEndpoint.objects.select_related(
                "user", "user__profile", "workspace"
            ).aget(key=key)
            # This call checks if the user is active, account is not deleted, and if it
            # belongs in the workspace. It's important to check this everytime an
            # operation is done because the permissions could have changed.
            check_method = UserSubjectType().is_in_workspace
            valid = await sync_to_async(check_method)(endpoint.user, endpoint.workspace)
            if not valid:
                return None
            return endpoint
        except MCPEndpoint.DoesNotExist:
            return None

    async def call_tool(self, name: str, arguments):
        async with _fresh_db_connection():
            return await self._call_tool(name, arguments)

    async def _call_tool(self, name: str, arguments):
        from jadawel.core.mcp.registries import mcp_tool_registry

        endpoint = await self.get_endpoint()
        if not endpoint:
            return _safe_tool_error(
                MCPErrorCode.ACCESS_DENIED,
                retryable=False,
                correlation_id=uuid4(),
            )
        tool = mcp_tool_registry.match_by_name(name)
        # Whether the endpoint may use the tool has to be checked here and not only
        # in `list_tools`: a client is free to skip `tools/list` and call a name it
        # already knows, so filtering the listing alone leaves every disabled tool,
        # and every tool the user didn't choose, reachable. The answer is
        # deliberately the same as for an unknown name — whether a tool exists but
        # is switched off is not information a caller needs.
        if not tool or not await sync_to_async(mcp_tool_registry.is_allowed)(
            endpoint, tool
        ):
            return _safe_tool_error(
                MCPErrorCode.TOOL_NOT_FOUND,
                retryable=False,
                correlation_id=uuid4(),
            )
        try:
            return await tool.call(endpoint, arguments)
        except SafeMCPToolError as exc:
            correlation_id = uuid4()
            logger.bind(
                correlation_id=str(correlation_id),
                tool=name,
                outcome="error",
                safe_reason=exc.code.value,
            ).error("MCP tool call rejected")
            return _safe_tool_error(
                exc.code,
                retryable=exc.retryable,
                correlation_id=correlation_id,
            )
        except Exception:
            correlation_id = uuid4()
            logger.bind(
                correlation_id=str(correlation_id),
                tool=name,
                outcome="error",
                safe_reason="MCP_TOOL_FAILED",
            ).error("MCP tool call failed")
            return _safe_tool_error(
                MCPErrorCode.TOOL_FAILED,
                retryable=False,
                correlation_id=correlation_id,
            )

    async def list_tools(self) -> list["Tool"]:
        async with _fresh_db_connection():
            return await self._list_tools()

    async def _list_tools(self) -> list["Tool"]:
        from jadawel.core.mcp.registries import mcp_tool_registry

        endpoint = await self.get_endpoint()
        if not endpoint:
            # It's only possible to respond with a list of `MCPTool` objects. If the
            # user isn't active anymore, then we can respond with an empty list,
            # insinuating that nothing is possible anymore.
            return []
        return await mcp_tool_registry.list_all_tools(endpoint)

    async def _handle_streamable_http(self, scope, receive, send) -> None:
        """
        Serves one Streamable HTTP request with its own stateless transport, like
        `StreamableHTTPSessionManager._handle_stateless_request`. The session manager
        itself needs an ASGI lifespan, which Channels' ProtocolTypeRouter does not
        forward.
        """

        import anyio
        from mcp.server.streamable_http import StreamableHTTPServerTransport

        transport = StreamableHTTPServerTransport(
            mcp_session_id=None, is_json_response_enabled=True
        )

        async def run_server(*, task_status=anyio.TASK_STATUS_IGNORED):
            async with transport.connect() as (read_stream, write_stream):
                task_status.started()
                try:
                    await self._mcp_server.run(
                        read_stream,
                        write_stream,
                        self._mcp_server.create_initialization_options(),
                        stateless=True,
                    )
                except Exception:
                    logger.error("Stateless MCP request failed")

        async with anyio.create_task_group() as tg:
            await tg.start(run_server)
            try:
                await transport.handle_request(scope, receive, send)
            finally:
                await transport.terminate()

    async def _answer_streamable_http(self, scope, receive, send) -> None:
        """
        Resolves the bearer of one `/mcp` request and answers it, or tells the client
        how to sign in when there is no valid one.
        """

        from starlette.requests import ClientDisconnect, Request
        from starlette.responses import JSONResponse

        from jadawel.core.mcp.auth import (
            INSUFFICIENT_SCOPE,
            INVALID_TOKEN,
            resolve_bearer,
            www_authenticate,
        )

        request = Request(scope, receive)
        scheme, _, value = request.headers.get("authorization", "").partition(" ")
        value = value.strip()
        endpoint, error = None, None
        has_bearer = scheme.lower() == "bearer" and bool(value)
        if has_bearer:
            endpoint, error = await resolve_bearer(value)

        if endpoint is None:
            # RFC 6750 section 3.1: no error code when no credentials were sent.
            body = (
                {"error": error or INVALID_TOKEN}
                if has_bearer
                else {"detail": "Authentication required."}
            )
            response = JSONResponse(
                body,
                status_code=403 if error == INSUFFICIENT_SCOPE else 401,
                headers={"WWW-Authenticate": www_authenticate(error)},
            )
            await response(scope, receive, send)
            return

        # Read here, because the transport logs a client that hangs up halfway
        # through sending its request as a server error.
        try:
            body = await request.body()
        except ClientDisconnect:
            logger.debug("MCP client disconnected before sending the full body.")
            return

        body_sent = False

        async def replay():
            # The transport gets the body again; afterwards the real `receive` is
            # used so it still sees `http.disconnect`.
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        endpoint_ctx = current_endpoint.set(endpoint)
        try:
            await self._handle_streamable_http(scope, replay, send)
        finally:
            current_endpoint.reset(endpoint_ctx)

    def sse_app(self) -> "Starlette":
        """
        Returns the ASGI application behind `/mcp`: Streamable HTTP on `/mcp` itself,
        and the older SSE connections on the address of a single endpoint.

        return: Starlette: The ASGI application for handling MCP connections.
        """

        from starlette.applications import Starlette
        from starlette.requests import Request
        from starlette.responses import Response
        from starlette.routing import Mount, Route

        server = self

        class StreamableHTTPApp:
            """
            Stateless Streamable HTTP. A class so Starlette's `Route` treats it as a
            raw ASGI app instead of a `func(request)` endpoint.
            """

            async def __call__(self, scope, receive, send) -> None:
                # `/mcp` is served next to Django, so what Django does around each
                # request happens here: a thread of its own, or every MCP request of
                # this process would wait for the same one, and no database
                # connection that went stale since the previous request.
                async with ThreadSensitiveContext():
                    async with _fresh_db_connection():
                        await server._answer_streamable_http(scope, receive, send)

        class AlreadyStreamedResponse(Response):
            """
            Sends nothing, because the SSE transport already sent a response. A normal
            one would make Starlette start a second response, which is an error.
            """

            async def __call__(self, scope, receive, send) -> None:
                return

        sse_path = "/mcp/{key}/sse"
        messages_path = "/mcp/messages/"
        sse = DjangoChannelsSseServerTransport(messages_path)

        async def handle_sse(request: Request) -> None:
            key = request.path_params["key"]
            key_ctx = current_key.set(key)

            async with _fresh_db_connection():
                endpoint = await self.get_endpoint()
            if not endpoint:
                # If there is no endpoint, then there is no need to start a
                # connection. It's valid to immediately respond with a 401 error.
                current_key.reset(key_ctx)
                return Response("Endpoint not found.", status_code=401)

            response_started = False
            send = request._send  # type: ignore[reportPrivateUsage]

            async def tracking_send(message):
                nonlocal response_started
                if message["type"] == "http.response.start":
                    response_started = True
                await send(message)

            try:
                async with sse.connect_sse(
                    request.scope,
                    request.receive,
                    tracking_send,
                ) as streams:
                    await self._mcp_server.run(
                        streams[0],
                        streams[1],
                        self._mcp_server.create_initialization_options(),
                    )
                return AlreadyStreamedResponse() if response_started else Response()
            except Exception as exc:
                # This is a known issue in FastMCP
                # (https://github.com/jlowin/fastmcp/issues/671) that is not causing any
                # critical issues in practice, but it does cause some noise in the logs.
                if not _is_sse_disconnect_teardown_error(exc):
                    logger.error("MCP SSE connection failed")
                if response_started:
                    return AlreadyStreamedResponse()
                return Response("MCP server error", status_code=500)
            finally:
                # Reset the context variable when done
                current_key.reset(key_ctx)

        # It might seem a bit hacky to use Starlette here instead of the existing
        # Django logic. However, it made more sense to stay as close to the recommended
        # code of the MCP library
        # https://github.com/modelcontextprotocol/python-sdk?tab=readme-ov-file#mounting-to-an-existing-asgi-server
        # for compatibility reasons. If anything changes in the Python SDK, which seems
        # to be active development, then we should remain close in terms of
        # compatibility.
        streamable_http_app = StreamableHTTPApp()
        app = Starlette(
            debug=False,
            routes=[
                # Only POST: a stateless server has no stream to offer on GET, and
                # the spec allows answering that with 405.
                Route("/mcp", endpoint=streamable_http_app, methods=["POST"]),
                Route("/mcp/", endpoint=streamable_http_app, methods=["POST"]),
                Route(sse_path, endpoint=handle_sse),
                # Used to be redirected here, which redirect_slashes no longer does.
                Route(f"{sse_path}/", endpoint=handle_sse),
                Mount(messages_path, app=sse.handle_post_message),
            ],
        )
        # The redirect would point clients to an http:// URL behind a TLS proxy.
        app.router.redirect_slashes = False
        return app


_jadawel_mcp = None


def get_jadawel_mcp_server() -> JadawelMCPServer:
    global _jadawel_mcp
    if _jadawel_mcp is None:
        _jadawel_mcp = JadawelMCPServer()
    return _jadawel_mcp
