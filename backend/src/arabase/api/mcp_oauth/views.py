"""The API behind the consent page and the list of connected assistants.

Both only accept the user's own JWT in the Authorization header. A browser never adds
that by itself, so another site can't approve an app with the user's session.
"""

from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q

from drf_spectacular.utils import OpenApiParameter, extend_schema
from oauth2_provider.exceptions import OAuthToolkitError
from oauth2_provider.models import get_application_model
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from arabase.api.mcp_oauth.errors import (
    ERROR_MCP_CONNECTION_CHANGED,
    ERROR_MCP_CONNECTION_NEEDS_REVIEW,
    ERROR_MCP_CONSENT_IMPERSONATED,
    ERROR_MCP_TOOLS_NOT_AVAILABLE,
)
from arabase.api.mcp_oauth.serializers import (
    ConnectionSerializer,
    ConnectionsSerializer,
    ConsentInfoSerializer,
    ConsentRedirectSerializer,
    ConsentSerializer,
    UpdateConnectionSerializer,
)
from arabase.api.mcp_protection.views import (
    ERROR_MCP_PROTECTION_NOT_READY,
    serialize_protected_fields,
)
from arabase.mcp.connections.actions import (
    ConnectMCPClientActionType,
    DisconnectMCPClientActionType,
    UpdateMCPConnectionToolsActionType,
)
from arabase.mcp.connections.handler import (
    MCPConnectionChanged,
    MCPConnectionHandler,
    MCPToolsNotAvailable,
)
from arabase.mcp.protection.models import (
    MCPProtectedFieldState,
    MCPProtectionLifecycleStatus,
)
from arabase.mcp.protection.policy_commands import MCPProtectionPolicyNotReady
from arabase.mcp.protection.readiness import MCPProtectionVaultNotReady
from arabase.mcp.tool_catalog import TOOL_GROUPS
from arabase.permissions.viewer_role import is_viewer
from jadawel.api.decorators import map_exceptions, validate_body
from jadawel.api.errors import ERROR_GROUP_DOES_NOT_EXIST, ERROR_USER_NOT_IN_GROUP
from jadawel.api.mcp.errors import ERROR_MCP_ENDPOINT_DOES_NOT_EXIST
from jadawel.api.schemas import get_error_schema
from jadawel.core.action.registries import action_type_registry
from jadawel.core.exceptions import UserNotInWorkspace, WorkspaceDoesNotExist
from jadawel.core.handler import CoreHandler
from jadawel.core.mcp.exceptions import MCPEndpointDoesNotExist
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.oauth.authorize import (
    deny_url,
    error_redirect_url,
    is_redirectable,
    issue_code,
    requested_legacy_key,
    validate_query,
)
from jadawel.core.mcp.oauth.throttling import MCPOAuthConsentRateThrottle
from jadawel.core.mcp.oauth.tokens import endpoint_ids_with_live_refresh_token
from jadawel.core.mcp.oauth.validators import LOOPBACK_HOSTS
from jadawel.core.mcp.operations import CreateMCPEndpointOperationType
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import WorkspaceUser
from jadawel.core.user.utils import is_user_impersonated

LEGACY_ENDPOINT_NOT_FOUND = "legacy_endpoint_not_found"


class ConsentImpersonated(Exception):
    """A staff member is signed in as the user."""


def _refuse_impersonated(user) -> None:
    """
    The app would keep its access to the account long after the staff member left it,
    and the person never said yes.
    """

    if is_user_impersonated(user):
        raise ConsentImpersonated()


class LegacyEndpointNotFound(Exception):
    """The old address's key matches none of the user's own endpoints."""


def _invalid_request(error: OAuthToolkitError) -> Response:
    oauthlib_error = error.oauthlib_error
    return Response(
        {"error": oauthlib_error.error, "detail": oauthlib_error.description},
        status=status.HTTP_400_BAD_REQUEST,
    )


def _legacy_endpoint_not_found() -> Response:
    # The same answer whether the key doesn't exist or is someone else's.
    return Response(
        {
            "error": LEGACY_ENDPOINT_NOT_FOUND,
            "detail": "The MCP endpoint of this URL doesn't exist or isn't yours.",
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _verified_host(application) -> str | None:
    """
    A CIMD client's details are served from its client_id URL, so the URL's host is
    who published them. A DCR client only says what it's called.
    """

    Application = get_application_model()
    if (
        application is None
        or application.registration_source != Application.RegistrationSource.CIMD
    ):
        return None
    return urlparse(application.client_id).hostname


def _client_info(credentials: dict) -> dict:
    application = get_application_model().objects.get(
        client_id=credentials["client_id"]
    )
    redirect_host = urlparse(credentials["redirect_uri"]).hostname
    verified_host = _verified_host(application)
    return {
        # The name is empty when the app doesn't send one.
        "client_name": application.name or verified_host or redirect_host,
        "verified_host": verified_host,
        "redirect_host": redirect_host,
        # Any program on the user's computer can receive a loopback redirect, so the
        # page tells the user to only go on if they started this themselves. What
        # counts is where this request goes, not what else the app registered.
        "loopback_only": redirect_host in LOOPBACK_HOSTS,
    }


def _sorted_tools(tools) -> list:
    order = {group: index for index, group in enumerate(TOOL_GROUPS)}
    return sorted(tools, key=lambda tool: order.get(tool.group, len(order)))


def _legacy_endpoint(authorize_request, user) -> MCPEndpoint | None:
    """
    The user's own key endpoint whose `/mcp/<key>/sse` address the app asked to sign
    in for. The app keeps connecting to that address with the key, so signing in
    changes nothing about what it can do.

    :raises LegacyEndpointNotFound: When the key matches none of the user's own
        endpoints.
    :return: The endpoint, or None when the app asked for `/mcp`.
    """

    key = requested_legacy_key(authorize_request)
    if key is None:
        return None
    endpoint = (
        MCPEndpoint.objects.select_related("workspace")
        .filter(
            key=key,
            user=user,
            oauth_client_id__isnull=True,
            workspace__workspaceuser__user=user,
        )
        .first()
    )
    if endpoint is None:
        raise LegacyEndpointNotFound()
    return endpoint


PROTECTED_STATES = (MCPProtectedFieldState.ACTIVE, MCPProtectedFieldState.SUSPENDED)


def _with_protected_field_count(queryset):
    return queryset.select_related("arabase_protection_policy").annotate(
        protected_field_count=Count(
            "arabase_protection_policy__protected_fields",
            filter=Q(
                arabase_protection_policy__protected_fields__state__in=PROTECTED_STATES
            ),
        )
    )


class MCPOAuthConsentView(APIView):
    permission_classes = (IsAuthenticated,)
    throttle_classes = (*APIView.throttle_classes, MCPOAuthConsentRateThrottle)

    @extend_schema(
        tags=["Arabase MCP connections"],
        operation_id="get_mcp_oauth_consent",
        description="What the consent page shows for an app's sign-in request.",
        parameters=[OpenApiParameter("query", str, required=True)],
        responses={
            200: ConsentInfoSerializer,
            403: get_error_schema(["ERROR_MCP_CONSENT_IMPERSONATED"]),
        },
    )
    @map_exceptions({ConsentImpersonated: ERROR_MCP_CONSENT_IMPERSONATED})
    def get(self, request):
        _refuse_impersonated(request.user)
        try:
            authorize_request, credentials = validate_query(
                request, request.user, request.query_params.get("query", "")
            )
        except OAuthToolkitError as error:
            return _invalid_request(error)

        try:
            legacy = _legacy_endpoint(authorize_request, request.user)
        except LegacyEndpointNotFound:
            return _legacy_endpoint_not_found()

        if legacy:
            workspaces = []
            tools = mcp_tool_registry.get_allowed_tools(legacy)
        else:
            workspaces = self._workspaces(request.user, credentials["client_id"])
            tools = mcp_tool_registry.get_enabled_tools()
        return Response(
            ConsentInfoSerializer(
                {
                    **_client_info(credentials),
                    "workspaces": workspaces,
                    "tools": _sorted_tools(tools),
                    "legacy_endpoint": legacy,
                }
            ).data
        )

    def _workspaces(self, user, client_id: str) -> list[dict]:
        """The workspaces the user may connect, with the connection they have."""

        handler = CoreHandler()
        workspaces = [
            workspace_user.workspace
            for workspace_user in WorkspaceUser.objects.filter(user=user)
            .select_related("workspace")
            .order_by("order", "id")
        ]
        allowed = [
            workspace
            for workspace in workspaces
            if handler.check_permissions(
                user,
                CreateMCPEndpointOperationType.type,
                workspace=workspace,
                context=workspace,
                raise_permission_exceptions=False,
            )
        ]
        connections = {
            endpoint.workspace_id: {
                "allowed_tools": [
                    tool.type for tool in mcp_tool_registry.get_allowed_tools(endpoint)
                ],
                "protected_field_count": endpoint.protected_field_count,
                "protected_fields": [
                    field
                    for field in serialize_protected_fields(
                        user, endpoint.arabase_protection_policy
                    )
                    if field["state"] in PROTECTED_STATES
                ],
                "paused": endpoint.arabase_protection_policy.lifecycle_status
                != MCPProtectionLifecycleStatus.ACTIVE,
            }
            for endpoint in _with_protected_field_count(
                MCPEndpoint.objects.filter(
                    user=user, oauth_client_id=client_id, workspace__in=allowed
                )
            )
        }
        return [
            {
                "id": workspace.id,
                "name": workspace.name,
                "read_only": is_viewer(user, workspace.id),
                "connection": connections.get(workspace.id),
            }
            for workspace in allowed
        ]

    @extend_schema(
        tags=["Arabase MCP connections"],
        operation_id="answer_mcp_oauth_consent",
        description="Approves or refuses an app's sign-in request.",
        request=ConsentSerializer,
        responses={
            200: ConsentRedirectSerializer,
            400: get_error_schema(
                [
                    "ERROR_USER_NOT_IN_GROUP",
                    "ERROR_MCP_TOOLS_NOT_AVAILABLE",
                    "ERROR_MCP_PROTECTION_NOT_READY",
                ]
            ),
            403: get_error_schema(["ERROR_MCP_CONSENT_IMPERSONATED"]),
            404: get_error_schema(["ERROR_GROUP_DOES_NOT_EXIST"]),
            409: get_error_schema(
                ["ERROR_MCP_CONNECTION_CHANGED", "ERROR_MCP_CONNECTION_NEEDS_REVIEW"]
            ),
        },
    )
    @map_exceptions(
        {
            ConsentImpersonated: ERROR_MCP_CONSENT_IMPERSONATED,
            WorkspaceDoesNotExist: ERROR_GROUP_DOES_NOT_EXIST,
            UserNotInWorkspace: ERROR_USER_NOT_IN_GROUP,
            MCPToolsNotAvailable: ERROR_MCP_TOOLS_NOT_AVAILABLE,
            MCPConnectionChanged: ERROR_MCP_CONNECTION_CHANGED,
            MCPProtectionPolicyNotReady: ERROR_MCP_CONNECTION_NEEDS_REVIEW,
            MCPProtectionVaultNotReady: ERROR_MCP_PROTECTION_NOT_READY,
        }
    )
    @validate_body(ConsentSerializer)
    def post(self, request, data):
        _refuse_impersonated(request.user)
        # Validated outside the transaction, because validation may fetch the app's
        # details over HTTP. The library checks the client again when it issues the
        # code, which only fetches them again when they're stale.
        try:
            authorize_request, credentials = validate_query(
                request, request.user, data["query"]
            )
        except OAuthToolkitError as error:
            return _invalid_request(error)

        if not data["allow"]:
            return self._redirect(deny_url(authorize_request, credentials))

        try:
            legacy = _legacy_endpoint(authorize_request, request.user)
        except LegacyEndpointNotFound:
            return _legacy_endpoint_not_found()

        try:
            # The connection only stays if a code was issued for it.
            with transaction.atomic():
                endpoint = legacy or self._connect(request.user, credentials, data)
                redirect_url = issue_code(authorize_request, credentials, endpoint)
        except OAuthToolkitError as error:
            if is_redirectable(error):
                return self._redirect(error_redirect_url(request, error))
            return _invalid_request(error)
        return self._redirect(redirect_url)

    def _redirect(self, url: str) -> Response:
        response = Response(ConsentRedirectSerializer({"redirect_url": url}).data)
        # It can carry an authorization code.
        response["Cache-Control"] = "no-store"
        return response

    def _connect(self, user, credentials: dict, data: dict) -> MCPEndpoint:
        workspace_id = data.get("workspace_id")
        if workspace_id is None:
            raise WorkspaceDoesNotExist()
        if not data.get("tools"):
            raise MCPToolsNotAvailable([])
        name_length = MCPEndpoint._meta.get_field("name").max_length
        return action_type_registry.get(ConnectMCPClientActionType.type).do(
            user,
            CoreHandler().get_workspace(workspace_id),
            credentials["client_id"],
            _client_info(credentials)["client_name"][:name_length],
            data["tools"],
            data["protected_field_ids"],
            data["confirm_empty_policy"],
            data["confirm_resume"],
        )


def _connection_data(user, endpoints) -> list[dict]:
    applications = get_application_model().objects.in_bulk(
        {endpoint.oauth_client_id for endpoint in endpoints}, field_name="client_id"
    )
    live = endpoint_ids_with_live_refresh_token(user)
    result = []
    for endpoint in endpoints:
        application = applications.get(endpoint.oauth_client_id)
        policy = endpoint.arabase_protection_policy
        result.append(
            {
                "id": endpoint.id,
                "client_name": (application and application.name) or endpoint.name,
                "verified_host": _verified_host(application),
                "workspace_id": endpoint.workspace_id,
                "workspace_name": endpoint.workspace.name,
                "read_only": is_viewer(user, endpoint.workspace_id),
                "allowed_tools": [
                    tool.type for tool in mcp_tool_registry.get_allowed_tools(endpoint)
                ],
                "created": endpoint.created,
                "signed_out": endpoint.id not in live,
                "protected_field_count": endpoint.protected_field_count,
                "lifecycle_status": policy.lifecycle_status,
                "safe_reason_code": policy.safe_reason_code,
            }
        )
    return result


class MCPConnectionsView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=["Arabase MCP connections"],
        operation_id="list_mcp_connections",
        description=(
            "Lists the assistants the user let in by signing in, one per app and "
            "workspace, with the address every MCP client connects to."
        ),
        responses={200: ConnectionsSerializer},
    )
    def get(self, request):
        endpoints = list(
            _with_protected_field_count(
                # A connection to a workspace the user left can't be used.
                MCPEndpoint.objects.filter(
                    id__in=MCPEndpoint.objects.filter(
                        user=request.user,
                        oauth_client_id__isnull=False,
                        workspace__workspaceuser__user=request.user,
                    ).values("id")
                ).select_related("workspace")
            )
        )
        return Response(
            ConnectionsSerializer(
                {
                    "mcp_url": settings.MCP_RESOURCE_URL,
                    "connections": _connection_data(request.user, endpoints),
                    "tools": _sorted_tools(mcp_tool_registry.get_enabled_tools()),
                }
            ).data
        )


class MCPConnectionView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=["Arabase MCP connections"],
        operation_id="update_mcp_connection",
        description=(
            "Changes what an assistant may do. It stays signed in and gets the new "
            "tools on its next request."
        ),
        request=UpdateConnectionSerializer,
        responses={
            200: ConnectionSerializer,
            400: get_error_schema(["ERROR_MCP_TOOLS_NOT_AVAILABLE"]),
            404: get_error_schema(["ERROR_MCP_ENDPOINT_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions(
        {
            UserNotInWorkspace: ERROR_USER_NOT_IN_GROUP,
            MCPEndpointDoesNotExist: ERROR_MCP_ENDPOINT_DOES_NOT_EXIST,
            MCPToolsNotAvailable: ERROR_MCP_TOOLS_NOT_AVAILABLE,
        }
    )
    @validate_body(UpdateConnectionSerializer)
    @transaction.atomic
    def patch(self, request, data, connection_id):
        endpoint = MCPConnectionHandler().get_connection(
            request.user,
            connection_id,
            base_queryset=MCPEndpoint.objects.select_for_update(of=("self",)),
        )
        action_type_registry.get(UpdateMCPConnectionToolsActionType.type).do(
            request.user, endpoint, data["allowed_tools"]
        )
        endpoint = _with_protected_field_count(
            MCPEndpoint.objects.select_related("workspace")
        ).get(id=endpoint.id)
        return Response(
            ConnectionSerializer(_connection_data(request.user, [endpoint])[0]).data
        )

    @extend_schema(
        tags=["Arabase MCP connections"],
        operation_id="delete_mcp_connection",
        description="Disconnects an assistant. Its next request is refused.",
        responses={
            204: None,
            404: get_error_schema(["ERROR_MCP_ENDPOINT_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions({MCPEndpointDoesNotExist: ERROR_MCP_ENDPOINT_DOES_NOT_EXIST})
    @transaction.atomic
    def delete(self, request, connection_id):
        endpoint = MCPConnectionHandler().get_connection(request.user, connection_id)
        action_type_registry.get(DisconnectMCPClientActionType.type).do(
            request.user, endpoint
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
