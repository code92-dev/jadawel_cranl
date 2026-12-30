import json
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence, Union

from django.core.exceptions import ImproperlyConfigured

from asgiref.sync import sync_to_async
from pydantic import BaseModel

from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.registry import Instance, Registry

if TYPE_CHECKING:
    from mcp import Tool
    from mcp.types import EmbeddedResource, ImageContent, TextContent

_call_notes: ContextVar[list[str] | None] = ContextVar("mcp_call_notes", default=None)


def add_mcp_call_note(text: str) -> None:
    """
    Adds a text of its own to the answer of the tool call that is running, after the
    result, so that a remark about the call never changes the shape of the result.
    """

    if (notes := _call_notes.get()) is not None:
        notes.append(text)


class MCPTool(Instance):
    """
    Base class for MCP tools.

    Subclasses must set ``type`` (used as both the registry key and the MCP
    tool name) and define a docstring (used as the MCP tool description).

    Set ``input_schema`` to a pydantic ``BaseModel`` subclass to
    auto-generate the JSON Schema and receive a validated instance in
    ``_sync_call``.

    Set ``enabled = False`` to prevent the tool from being exposed to MCP
    clients. Disabled tools will be re-enabled once users can control tool
    availability through the UI.
    """

    input_schema: type[BaseModel] | None = None
    """Pydantic model for the tool's input. Used to generate the JSON Schema."""

    enabled: bool = True
    """Whether the tool is available to MCP clients."""

    title: str | None = None
    """Short English label. The frontend translates it when it knows the tool."""

    group: str = "other"
    """The group the tool is listed under when choosing what an assistant may do."""

    read_only: bool = False
    """Whether the tool never changes anything. False unless a tool says so, because
    read-only tools are the ones chosen by default for a new connection."""

    destructive: bool | None = None
    """Whether the tool deletes or replaces existing data. None is unknown, which an
    MCP client treats as a yes."""

    @property
    def display_title(self) -> str:
        return self.title or self.type.replace("_", " ").capitalize()

    @property
    def name(self) -> str:
        """MCP tool name, derived from ``type``."""
        return self.type

    def get_name(self) -> str:
        return self.type

    async def list(self, endpoint: MCPEndpoint) -> List["Tool"]:
        """
        Return the MCP Tool definition(s) for this tool.

        The default implementation builds a single Tool from ``type``
        (as name), the class docstring (as description) and
        ``input_schema``. Override for custom behaviour.
        """
        from mcp import Tool
        from mcp.types import ToolAnnotations

        schema = (
            self.input_schema.model_json_schema()
            if self.input_schema
            else {"type": "object", "properties": {}}
        )
        description = self.__class__.__doc__
        if description:
            description = " ".join(description.split())
        return [
            Tool(
                name=self.type,
                title=self.display_title,
                description=description,
                inputSchema=schema,
                annotations=ToolAnnotations(
                    readOnlyHint=self.read_only,
                    destructiveHint=self.destructive,
                    openWorldHint=False,
                ),
            )
        ]

    async def call(
        self,
        endpoint: MCPEndpoint,
        call_arguments: Dict[str, Any],
    ) -> Sequence[Union["TextContent", "ImageContent", "EmbeddedResource"]]:
        """
        Execute the tool and return MCP content.

        The default implementation calls ``_sync_call`` inside
        ``sync_to_async``, serialises the result as JSON (or plain text if
        already a string), and wraps exceptions in an error message.

        Override ``_sync_call`` for the common case.  Override ``call``
        directly only when you need full async control.
        """
        from mcp.types import TextContent

        if self.input_schema:
            args = self.input_schema(**call_arguments)
        else:
            args = call_arguments
        # The thread that runs the call appends to this same list.
        notes: list[str] = []
        token = _call_notes.set(notes)
        try:
            result = await sync_to_async(mcp_tool_registry.call_sync)(
                self, endpoint, args
            )
        finally:
            _call_notes.reset(token)
        text = result if isinstance(result, str) else json.dumps(result)
        return [TextContent(type="text", text=item) for item in [text, *notes]]

    def _sync_call(self, endpoint: MCPEndpoint, args: Any) -> Any:
        """
        Synchronous implementation of the tool logic.

        ``args`` is a validated instance of ``input_schema`` (a pydantic model)
        when ``input_schema`` is set, otherwise the raw dict.

        Return a string for plain-text responses or any JSON-serialisable
        value.  Raise an exception to signal an error to the client.
        """
        raise NotImplementedError("Implement _sync_call or override call.")


class MCPToolRegistry(Registry[MCPTool]):
    name = "mcp_tools"

    def __init__(self):
        super().__init__()
        self._call_interceptor: (
            Callable[[MCPEndpoint, MCPTool, Any, Callable[[], Any]], Any] | None
        ) = None
        self._tool_filter: (
            Callable[[MCPEndpoint, List[MCPTool]], List[MCPTool]] | None
        ) = None

    def call_sync(self, tool: MCPTool, endpoint: MCPEndpoint, args: Any) -> Any:
        """Execute a validated tool call through the registered interceptor."""

        execute = lambda: tool._sync_call(endpoint, args)
        if self._call_interceptor is None:
            return execute()
        return self._call_interceptor(endpoint, tool, args, execute)

    def register_call_interceptor(
        self,
        interceptor: Callable[[MCPEndpoint, MCPTool, Any, Callable[[], Any]], Any],
    ) -> None:
        """Register the one process-wide synchronous MCP call interceptor."""

        if self._call_interceptor is not None:
            raise ImproperlyConfigured(
                "Only one MCP tool call interceptor can be registered."
            )
        self._call_interceptor = interceptor

    def register_tool_filter(
        self, tool_filter: Callable[[MCPEndpoint, List[MCPTool]], List[MCPTool]]
    ) -> None:
        """
        Fork: registers what takes tools away from an endpoint because of who it acts
        for. It may query the database. See PATCHES.md.
        """

        if self._tool_filter is not None:
            raise ImproperlyConfigured("Only one MCP tool filter can be registered.")
        self._tool_filter = tool_filter

    @property
    def call_interceptor(
        self,
    ) -> Callable[[MCPEndpoint, MCPTool, Any, Callable[[], Any]], Any] | None:
        return self._call_interceptor

    async def list_all_tools(self, endpoint: MCPEndpoint) -> List["Tool"]:
        """Return only the tools the given endpoint may use."""
        all_tools: List["Tool"] = []
        for mcp in await sync_to_async(self.get_allowed_tools)(endpoint):
            tools = await mcp.list(endpoint)
            all_tools.extend(tools)
        return all_tools

    def get_enabled_tools(self) -> List[MCPTool]:
        """Return every tool that can be offered to MCP clients."""
        return [tool for tool in self.registry.values() if tool.enabled]

    def is_allowed(self, endpoint: MCPEndpoint, tool: MCPTool) -> bool:
        """Whether the endpoint may use the tool. Can query the database."""

        return bool(self._filter(endpoint, [tool]))

    def _filter(self, endpoint: MCPEndpoint, tools: List[MCPTool]) -> List[MCPTool]:
        tools = [tool for tool in tools if self._is_granted(endpoint, tool)]
        if tools and self._tool_filter is not None:
            tools = self._tool_filter(endpoint, tools)
        return tools

    def _is_granted(self, endpoint: MCPEndpoint, tool: MCPTool) -> bool:
        """
        An OAuth grant only has the tools the user chose, so one without a list has
        none.
        """

        if not tool.enabled:
            return False
        if endpoint.allowed_tools is None:
            return endpoint.oauth_client_id is None
        return tool.type in endpoint.allowed_tools

    def get_allowed_tools(self, endpoint: MCPEndpoint) -> List[MCPTool]:
        """Return the enabled tools the endpoint may use. Can query the database."""
        return self._filter(endpoint, list(self.registry.values()))

    def match_by_name(self, name: str) -> Optional[MCPTool]:
        """Return the tool registered under ``name``, or None."""
        return self.registry.get(name)


mcp_tool_registry = MCPToolRegistry()
