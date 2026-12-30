import dataclasses

from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from arabase.mcp.connections.handler import MCPConnectionHandler
from jadawel.core.action.registries import ActionType, ActionTypeDescription
from jadawel.core.action.scopes import (
    WORKSPACE_ACTION_CONTEXT,
    WorkspaceActionScopeType,
)
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.models import Workspace


class _MCPConnectionActionType(ActionType):
    """Audits a change to a connection. Undoing one would hand out access again."""

    analytics_params = ["endpoint_id", "workspace_id"]

    @classmethod
    def scope(cls, workspace_id: int):
        return WorkspaceActionScopeType.value(workspace_id)


class ConnectMCPClientActionType(_MCPConnectionActionType):
    type = "connect_mcp_client"
    description = ActionTypeDescription(
        _("Connect assistant"),
        _('The assistant "%(client_name)s" was connected with %(tool_count)s tools'),
        WORKSPACE_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params:
        endpoint_id: int
        client_id: str
        client_name: str
        workspace_id: int
        workspace_name: str
        allowed_tools: list[str]
        tool_count: int
        reconnect: bool

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        workspace: Workspace,
        client_id: str,
        name: str,
        allowed_tools: list[str],
        protected_field_ids: list[int] | None,
        confirm_empty_policy: bool,
        confirm_resume: bool = False,
    ) -> MCPEndpoint:
        endpoint, created = MCPConnectionHandler().connect(
            user,
            workspace,
            client_id,
            name,
            allowed_tools,
            protected_field_ids,
            confirm_empty_policy,
            confirm_resume,
        )
        cls.register_action(
            user,
            cls.Params(
                endpoint.id,
                client_id,
                name,
                workspace.id,
                workspace.name,
                endpoint.allowed_tools,
                len(endpoint.allowed_tools),
                not created,
            ),
            cls.scope(workspace.id),
            workspace,
        )
        return endpoint


class UpdateMCPConnectionToolsActionType(_MCPConnectionActionType):
    type = "update_mcp_connection_tools"
    description = ActionTypeDescription(
        _("Change what an assistant may do"),
        _('The tools of the assistant "%(client_name)s" were changed'),
        WORKSPACE_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params:
        endpoint_id: int
        client_name: str
        workspace_id: int
        workspace_name: str
        allowed_tools: list[str]
        original_allowed_tools: list[str]

    @classmethod
    def do(
        cls, user: AbstractUser, endpoint: MCPEndpoint, allowed_tools: list[str]
    ) -> None:
        original = list(endpoint.allowed_tools or [])
        MCPConnectionHandler().update_tools(user, endpoint, allowed_tools)
        workspace = endpoint.workspace
        cls.register_action(
            user,
            cls.Params(
                endpoint.id,
                endpoint.name,
                workspace.id,
                workspace.name,
                endpoint.allowed_tools,
                original,
            ),
            cls.scope(workspace.id),
            workspace,
        )


class DisconnectMCPClientActionType(_MCPConnectionActionType):
    type = "disconnect_mcp_client"
    description = ActionTypeDescription(
        _("Disconnect assistant"),
        _('The assistant "%(client_name)s" was disconnected'),
        WORKSPACE_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params:
        endpoint_id: int
        client_id: str
        client_name: str
        workspace_id: int
        workspace_name: str

    @classmethod
    def do(cls, user: AbstractUser, endpoint: MCPEndpoint) -> None:
        workspace = endpoint.workspace
        params = cls.Params(
            endpoint.id,
            endpoint.oauth_client_id,
            endpoint.name,
            workspace.id,
            workspace.name,
        )
        # Deleting the endpoint revokes its tokens, see `jadawel.core.mcp.receivers`.
        endpoint.delete()
        cls.register_action(user, params, cls.scope(workspace.id), workspace)


def register_mcp_connection_action_types() -> None:
    from jadawel.core.action.registries import action_type_registry

    for action_type in (
        ConnectMCPClientActionType(),
        UpdateMCPConnectionToolsActionType(),
        DisconnectMCPClientActionType(),
    ):
        action_type_registry.register(action_type)
