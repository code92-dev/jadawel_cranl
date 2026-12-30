"""Which tools an assistant gets that is connected by a workspace viewer.

Every tool checks the rights of the person it acts for, so a viewer's assistant can't
change anything as it is. Without this it would be offered the tools to do so and find
out one error at a time. The role is looked up on every request, so it also holds for a
connection from before the person became a viewer, and ends when they no longer are.
"""

from typing import List

from arabase.permissions.viewer_role import is_viewer_now
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import MCPTool


def filter_tools_of_viewer(
    endpoint: MCPEndpoint, tools: List[MCPTool]
) -> List[MCPTool]:
    """A tool counts as changing something unless the catalog says that it reads."""

    if all(tool.read_only for tool in tools) or not is_viewer_now(
        endpoint.user_id, endpoint.workspace_id
    ):
        return tools
    return [tool for tool in tools if tool.read_only]
