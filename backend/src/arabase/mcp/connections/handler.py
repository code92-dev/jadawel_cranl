"""Connections: assistants a person let into a workspace by signing in at `/mcp`.

Each approved assistant and workspace is one ``MCPEndpoint`` without a key, so the
protected fields, page artifacts and audit of an endpoint apply to it unchanged.
"""

from django.db.models import QuerySet

from rest_framework.exceptions import ValidationError

from arabase.mcp.protection.lifecycle import record_policy_became_nonempty
from arabase.mcp.protection.models import (
    MCPProtectedField,
    MCPProtectionLifecycleStatus,
    MCPProtectionPolicy,
)
from arabase.mcp.protection.policy_commands import (
    load_and_validate_protected_fields,
    reactivate_mcp_protection_policy,
)
from arabase.mcp.protection.readiness import (
    ensure_policy_admission_allowed,
    ensure_protection_vault_ready,
)
from arabase.permissions.viewer_role import is_viewer_now
from jadawel.core.handler import CoreHandler
from jadawel.core.mcp.exceptions import MCPEndpointDoesNotExist
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.operations import (
    CreateMCPEndpointOperationType,
    UpdateMCPEndpointOperationType,
)
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import Workspace, WorkspaceUser


class MCPToolsNotAvailable(Exception):
    """A chosen tool doesn't exist, is switched off or is not for this person."""

    def __init__(self, names: list[str]):
        self.names = names
        super().__init__(f"Unknown tools: {', '.join(names)}.")


class MCPConnectionChanged(Exception):
    """The connection isn't what the person saw when they pressed Allow."""


def check_tools(names: list[str], user, workspace: Workspace) -> list[str]:
    """
    :raises MCPToolsNotAvailable: When a name isn't an enabled tool, or changes
        something in a workspace where the user only reads.
    :return: The names in registry order.
    """

    read_only = is_viewer_now(user.id, workspace.id)
    enabled = [
        tool.type
        for tool in mcp_tool_registry.get_enabled_tools()
        if tool.read_only or not read_only
    ]
    unknown = sorted(set(names) - set(enabled))
    if unknown:
        raise MCPToolsNotAvailable(unknown)
    return [name for name in enabled if name in set(names)]


class MCPConnectionHandler:
    def get_connection(
        self, user, connection_id: int, base_queryset: QuerySet | None = None
    ) -> MCPEndpoint:
        """
        Fetches one of the user's own connections. There is no permission check: a
        person can always disconnect what they connected.

        :raises MCPEndpointDoesNotExist: When the user has no such connection.
        """

        if base_queryset is None:
            base_queryset = MCPEndpoint.objects
        try:
            return base_queryset.select_related("workspace").get(
                id=connection_id, user=user, oauth_client_id__isnull=False
            )
        except MCPEndpoint.DoesNotExist:
            raise MCPEndpointDoesNotExist(
                f"The MCP connection with id {connection_id} does not exist."
            )

    def connect(
        self,
        user,
        workspace: Workspace,
        client_id: str,
        name: str,
        allowed_tools: list[str],
        protected_field_ids: list[int] | None,
        confirm_empty_policy: bool,
        confirm_resume: bool = False,
    ) -> tuple[MCPEndpoint, bool]:
        """
        Creates the connection the person approved, or renews the one they already
        have for this app and workspace. Must run in a transaction.

        :param protected_field_ids: The fields to protect in a new connection. None
            says the person saw an existing connection, which keeps its fields.
        :param confirm_empty_policy: The person saw that the assistant can read every
            value. Required when nothing is protected.
        :param confirm_resume: The person saw that the connection is paused and wants
            it back. Required when it is.
        :raises MCPToolsNotAvailable: When a chosen tool can't be granted.
        :raises MCPConnectionChanged: When the connection was made, removed or paused
            since the person opened the consent page.
        :raises MCPProtectionPolicyNotReady: When an existing connection's protected
            fields have to be reviewed first.
        :return: The connection, and whether it is new.
        """

        # Removing the member deletes this row and then signs their apps out. With
        # the row locked, a removal running at the same time either waits and then
        # covers this connection too, or commits first and the check below fails.
        WorkspaceUser.objects.select_for_update().filter(
            user=user, workspace=workspace
        ).first()
        CoreHandler().check_permissions(
            user,
            CreateMCPEndpointOperationType.type,
            workspace=workspace,
            context=workspace,
        )
        allowed_tools = check_tools(allowed_tools, user, workspace)
        endpoint = (
            MCPEndpoint.objects.select_for_update(of=("self",))
            .filter(user=user, workspace=workspace, oauth_client_id=client_id)
            .first()
        )
        if endpoint is None:
            endpoint = self._create(
                user,
                workspace,
                client_id,
                name,
                allowed_tools,
                protected_field_ids,
                confirm_empty_policy,
            )
            return endpoint, True

        if protected_field_ids is not None:
            raise MCPConnectionChanged
        CoreHandler().check_permissions(
            user,
            UpdateMCPEndpointOperationType.type,
            workspace=workspace,
            context=endpoint,
        )
        policy = MCPProtectionPolicy.objects.select_for_update().get(endpoint=endpoint)
        if not policy.protected_fields.exists():
            self._require_confirmation(confirm_empty_policy)
        if policy.lifecycle_status != MCPProtectionLifecycleStatus.ACTIVE:
            # Pressing Allow, with the protected fields on screen and knowing that it
            # was paused, is the review a suspended connection waits for.
            if not confirm_resume:
                raise MCPConnectionChanged
            reactivate_mcp_protection_policy(
                user=user, endpoint_id=endpoint.id, expected_revision=policy.revision
            )
        # The app may have been renamed since it was first connected.
        endpoint.name = name
        endpoint.allowed_tools = allowed_tools
        endpoint.save(update_fields=["name", "allowed_tools"])
        return endpoint, False

    def _create(
        self,
        user,
        workspace,
        client_id,
        name,
        allowed_tools,
        protected_field_ids,
        confirm_empty_policy,
    ) -> MCPEndpoint:
        if protected_field_ids is None:
            raise MCPConnectionChanged
        if protected_field_ids:
            ensure_policy_admission_allowed(user)
            ensure_protection_vault_ready()
        else:
            self._require_confirmation(confirm_empty_policy)
        fields = load_and_validate_protected_fields(
            user, workspace, protected_field_ids
        )
        # The locked workspace user keeps a parallel approval of the same person
        # out, so this can't run into the unique constraint.
        endpoint = MCPEndpoint.objects.create(
            user=user,
            workspace=workspace,
            oauth_client_id=client_id,
            name=name,
            allowed_tools=allowed_tools,
            key=None,
        )
        # The policy itself is made with every endpoint, see `lifecycle`.
        policy = MCPProtectionPolicy.objects.get(endpoint=endpoint)
        if fields:
            MCPProtectedField.objects.bulk_create(
                [MCPProtectedField(policy=policy, field=field) for field in fields]
            )
            record_policy_became_nonempty(policy=policy, actor=user)
        return endpoint

    def _require_confirmation(self, confirm_empty_policy: bool) -> None:
        if not confirm_empty_policy:
            raise ValidationError(
                {
                    "confirm_empty_policy": (
                        "Confirm that the assistant can read every value."
                    )
                }
            )

    def update_tools(self, user, endpoint: MCPEndpoint, names: list[str]) -> None:
        """
        Replaces the tools of a connection. Takes effect on the next request, so the
        assistant doesn't need to sign in again. Taking tools away needs no
        permission, like disconnecting.

        :raises MCPToolsNotAvailable: When a name isn't an enabled tool.
        """

        stored = endpoint.allowed_tools or []
        if set(names) - set(stored):
            CoreHandler().check_permissions(
                user,
                UpdateMCPEndpointOperationType.type,
                workspace=endpoint.workspace,
                context=endpoint,
            )
        endpoint.allowed_tools = check_tools(names, user, endpoint.workspace)
        endpoint.save(update_fields=["allowed_tools"])
