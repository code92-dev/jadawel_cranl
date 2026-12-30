"""What each MCP tool does, for the person choosing what an assistant may use.

A tool that isn't listed here is still offered, in the "other" group and as one that
changes data, so it is never among the tools chosen by default. A tool class can also
set these attributes itself.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from jadawel.core.mcp.registries import MCPTool

GROUP_DATABASE_READ = "database_read"
GROUP_DATABASE_EDIT = "database_edit"
GROUP_DATABASE_DELETE = "database_delete"
GROUP_PAGE_READ = "page_read"
GROUP_PAGE_EDIT = "page_edit"
GROUP_UNDO = "undo"
GROUP_OTHER = MCPTool.group

# The order the groups are shown in.
TOOL_GROUPS = (
    GROUP_DATABASE_READ,
    GROUP_DATABASE_EDIT,
    GROUP_DATABASE_DELETE,
    GROUP_PAGE_READ,
    GROUP_PAGE_EDIT,
    GROUP_UNDO,
    GROUP_OTHER,
)


@dataclass(frozen=True, slots=True)
class ToolDescription:
    group: str
    title: str
    read_only: bool = False
    destructive: bool = False


MCP_TOOL_CATALOG = {
    "list_databases": ToolDescription(
        GROUP_DATABASE_READ, "List databases", read_only=True
    ),
    "list_tables": ToolDescription(GROUP_DATABASE_READ, "List tables", read_only=True),
    "get_table_schema": ToolDescription(
        GROUP_DATABASE_READ, "Read table fields", read_only=True
    ),
    "list_table_rows": ToolDescription(
        GROUP_DATABASE_READ, "Read rows", read_only=True
    ),
    "create_database": ToolDescription(GROUP_DATABASE_EDIT, "Create databases"),
    "create_table": ToolDescription(GROUP_DATABASE_EDIT, "Create tables"),
    "update_table": ToolDescription(GROUP_DATABASE_EDIT, "Rename tables"),
    "create_fields": ToolDescription(GROUP_DATABASE_EDIT, "Create fields"),
    "update_fields": ToolDescription(
        GROUP_DATABASE_EDIT, "Change fields", destructive=True
    ),
    "create_rows": ToolDescription(GROUP_DATABASE_EDIT, "Create rows"),
    "update_rows": ToolDescription(
        GROUP_DATABASE_EDIT, "Change rows", destructive=True
    ),
    "delete_rows": ToolDescription(
        GROUP_DATABASE_DELETE, "Delete rows", destructive=True
    ),
    "delete_fields": ToolDescription(
        GROUP_DATABASE_DELETE, "Delete fields", destructive=True
    ),
    "delete_table": ToolDescription(
        GROUP_DATABASE_DELETE, "Delete tables", destructive=True
    ),
    "list_page_views": ToolDescription(GROUP_PAGE_READ, "List pages", read_only=True),
    "get_page_view": ToolDescription(GROUP_PAGE_READ, "Read pages", read_only=True),
    "list_page_view_revisions": ToolDescription(
        GROUP_PAGE_READ, "List page versions", read_only=True
    ),
    "create_page_view": ToolDescription(GROUP_PAGE_EDIT, "Create pages"),
    "update_page_view": ToolDescription(
        GROUP_PAGE_EDIT, "Change pages", destructive=True
    ),
    "restore_page_view_revision": ToolDescription(
        GROUP_PAGE_EDIT, "Restore page versions", destructive=True
    ),
    # A group of its own, because they belong to every kind of change. A connection
    # that may only read never gets them by default, and has nothing to undo.
    "undo": ToolDescription(GROUP_UNDO, "Undo own changes", destructive=True),
    "redo": ToolDescription(GROUP_UNDO, "Redo own changes", destructive=True),
}


def describe_mcp_tools(tools: Iterable[MCPTool]) -> None:
    """Put the catalog's description on the registered tools."""

    for tool in tools:
        description = MCP_TOOL_CATALOG.get(tool.type)
        if description is None:
            continue
        tool.group = description.group
        tool.title = description.title
        tool.read_only = description.read_only
        tool.destructive = description.destructive
