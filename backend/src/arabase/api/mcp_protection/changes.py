"""What an assistant changed over MCP, for the person who connected it."""

from django.db import transaction

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from arabase.mcp.undo.exceptions import UndoRefusal
from arabase.mcp.undo.service import list_recent_changes, replay_change_as_person
from jadawel.api.decorators import map_exceptions, validate_body
from jadawel.api.errors import ERROR_USER_NOT_IN_GROUP
from jadawel.api.mcp.errors import ERROR_MCP_ENDPOINT_DOES_NOT_EXIST
from jadawel.api.schemas import get_error_schema
from jadawel.core.exceptions import UserNotInWorkspace
from jadawel.core.mcp.errors import SafeMCPToolError
from jadawel.core.mcp.exceptions import MCPEndpointDoesNotExist
from jadawel.core.mcp.handler import MCPEndpointHandler


class McpChangeSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    created_on = serializers.DateTimeField()
    undone = serializers.BooleanField()
    can_undo = serializers.BooleanField()
    can_redo = serializers.BooleanField()
    actions = serializers.ListField(child=serializers.DictField())


class ReplayMcpChangeSerializer(serializers.Serializer):
    change_id = serializers.UUIDField()
    command = serializers.ChoiceField(choices=("undo", "redo"))


class McpChangesResponseSerializer(serializers.Serializer):
    status = serializers.CharField(required=False)
    reason = serializers.ChoiceField(choices=list(UndoRefusal), required=False)
    changes = McpChangeSerializer(many=True)


_ERRORS = {
    MCPEndpointDoesNotExist: ERROR_MCP_ENDPOINT_DOES_NOT_EXIST,
    UserNotInWorkspace: ERROR_USER_NOT_IN_GROUP,
}


class McpEndpointChangesView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=["Arabase MCP protection"],
        operation_id="list_mcp_endpoint_changes",
        description="Lists the latest changes made through one of the user's own MCP "
        "connections, for as long as they can be undone.",
        responses={
            200: McpChangesResponseSerializer,
            404: get_error_schema(["ERROR_MCP_ENDPOINT_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions(_ERRORS)
    def get(self, request: Request, endpoint_id: int) -> Response:
        endpoint = MCPEndpointHandler().get_endpoint(request.user, endpoint_id)
        return self._respond(endpoint)

    @extend_schema(
        tags=["Arabase MCP protection"],
        operation_id="replay_mcp_endpoint_change",
        description="Undoes one of the changes, or redoes the one undone last. The "
        "status is `refused` with a `reason` when it would overwrite newer work.",
        request=ReplayMcpChangeSerializer,
        responses={
            200: McpChangesResponseSerializer,
            404: get_error_schema(["ERROR_MCP_ENDPOINT_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions(_ERRORS)
    @validate_body(ReplayMcpChangeSerializer)
    @transaction.atomic
    def post(self, request: Request, endpoint_id: int, data: dict) -> Response:
        endpoint = MCPEndpointHandler().get_endpoint(request.user, endpoint_id)
        try:
            result = replay_change_as_person(
                endpoint, data["change_id"], redo=data["command"] == "redo"
            )
        except SafeMCPToolError:
            return self._respond(
                endpoint, status="refused", reason=UndoRefusal.PROTECTED
            )
        extra = {"status": result.status}
        if result.refusal is not None:
            extra["reason"] = result.refusal
        return self._respond(endpoint, **extra)

    def _respond(self, endpoint, **extra) -> Response:
        return Response(
            McpChangesResponseSerializer(
                {**extra, "changes": list_recent_changes(endpoint)}
            ).data
        )
