from django.conf import settings
from django.db import transaction

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from jadawel.api.decorators import map_exceptions
from jadawel.api.pagination import PageNumberPagination
from jadawel.api.schemas import CLIENT_SESSION_ID_SCHEMA_PARAMETER, get_error_schema
from jadawel.api.serializers import get_example_pagination_serializer_class
from jadawel.contrib.automation.api.history.errors import (
    ERROR_AUTOMATION_NODE_HISTORY_DOES_NOT_EXIST,
    ERROR_AUTOMATION_WORKFLOW_HISTORY_CANCELLATION_ALREADY_REQUESTED,
    ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST,
    ERROR_AUTOMATION_WORKFLOW_HISTORY_NOT_RUNNING,
)
from jadawel.contrib.automation.api.workflows.serializers import (
    AutomationNodeHistoryResultSerializer,
    AutomationNodeHistorySerializer,
    AutomationWorkflowHistorySerializer,
)
from jadawel.contrib.automation.history.exceptions import (
    AutomationNodeHistoryDoesNotExist,
    AutomationWorkflowHistoryCancellationAlreadyRequested,
    AutomationWorkflowHistoryDoesNotExist,
    AutomationWorkflowHistoryNotRunning,
)
from jadawel.contrib.automation.history.service import AutomationHistoryService

AUTOMATION_HISTORY_TAG = "Automation history"


class AutomationNodeHistoriesView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="workflow_history_id",
                location=OpenApiParameter.PATH,
                type=OpenApiTypes.INT,
                description="The id of the run.",
            ),
            OpenApiParameter(
                name="page",
                location=OpenApiParameter.QUERY,
                type=OpenApiTypes.INT,
                description="Which page of steps to return.",
            ),
            OpenApiParameter(
                name="size",
                location=OpenApiParameter.QUERY,
                type=OpenApiTypes.INT,
                description="How many steps a page has.",
            ),
        ],
        tags=[AUTOMATION_HISTORY_TAG],
        operation_id="get_automation_node_histories",
        description=(
            "Lists the steps of a run in the order they started. The `result` only has "
            "the branch that was taken (`edge`) and whether the run went back to an "
            "earlier step (`went_back`). The whole result of a step has its own "
            "endpoint, because it can be large."
        ),
        responses={
            200: get_example_pagination_serializer_class(
                AutomationNodeHistorySerializer
            ),
            400: get_error_schema(["ERROR_PAGE_SIZE_LIMIT", "ERROR_INVALID_PAGE"]),
            404: get_error_schema(["ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions(
        {
            AutomationWorkflowHistoryDoesNotExist: (
                ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST
            ),
        }
    )
    def get(self, request, workflow_history_id: int):
        service = AutomationHistoryService()
        paginator = PageNumberPagination(
            limit_page_size=settings.AUTOMATION_HISTORY_PAGE_SIZE_LIMIT
        )
        page = paginator.paginate_queryset(
            service.get_node_histories(request.user, workflow_history_id),
            request,
            self,
        )
        service.handler.summarize_results(page)
        return paginator.get_paginated_response(
            AutomationNodeHistorySerializer(page, many=True).data
        )


class AutomationNodeHistoryResultView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="node_history_id",
                location=OpenApiParameter.PATH,
                type=OpenApiTypes.INT,
                description="The id of the step of a run.",
            ),
        ],
        tags=[AUTOMATION_HISTORY_TAG],
        operation_id="get_automation_node_history_result",
        description="Returns the result of a step of a run.",
        responses={
            200: AutomationNodeHistoryResultSerializer,
            404: get_error_schema(
                [
                    "ERROR_AUTOMATION_NODE_HISTORY_DOES_NOT_EXIST",
                    "ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST",
                ]
            ),
        },
    )
    @map_exceptions(
        {
            AutomationNodeHistoryDoesNotExist: (
                ERROR_AUTOMATION_NODE_HISTORY_DOES_NOT_EXIST
            ),
            AutomationWorkflowHistoryDoesNotExist: (
                ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST
            ),
        }
    )
    def get(self, request, node_history_id: int):
        result = AutomationHistoryService().get_node_history_result(
            request.user, node_history_id
        )
        return Response(AutomationNodeHistoryResultSerializer({"result": result}).data)


class CancelAutomationWorkflowHistoryView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="workflow_history_id",
                location=OpenApiParameter.PATH,
                type=OpenApiTypes.INT,
                description="The id of the workflow history to cancel.",
            ),
            CLIENT_SESSION_ID_SCHEMA_PARAMETER,
        ],
        tags=[AUTOMATION_HISTORY_TAG],
        operation_id="cancel_automation_workflow_history",
        description=(
            "Requests the cancellation of a running workflow. The run stops before "
            "the next node is dispatched; the node currently running is not "
            "interrupted. If the run completes before the cancellation takes "
            "effect, it resolves as completed. Only the first request is "
            "recorded: a later one is refused so that the requester is known "
            "precisely."
        ),
        request=None,
        responses={
            200: AutomationWorkflowHistorySerializer,
            400: get_error_schema(
                [
                    "ERROR_AUTOMATION_WORKFLOW_HISTORY_NOT_RUNNING",
                    "ERROR_AUTOMATION_WORKFLOW_HISTORY_CANCELLATION_ALREADY_REQUESTED",
                ]
            ),
            404: get_error_schema(["ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST"]),
        },
    )
    @transaction.atomic
    @map_exceptions(
        {
            AutomationWorkflowHistoryDoesNotExist: (
                ERROR_AUTOMATION_WORKFLOW_HISTORY_DOES_NOT_EXIST
            ),
            AutomationWorkflowHistoryNotRunning: (
                ERROR_AUTOMATION_WORKFLOW_HISTORY_NOT_RUNNING
            ),
            AutomationWorkflowHistoryCancellationAlreadyRequested: (
                ERROR_AUTOMATION_WORKFLOW_HISTORY_CANCELLATION_ALREADY_REQUESTED
            ),
        }
    )
    def post(self, request, workflow_history_id: int):
        service = AutomationHistoryService()
        workflow_history = service.request_cancellation(
            request.user, workflow_history_id
        )
        service.handler.load_node_histories([workflow_history])
        serializer = AutomationWorkflowHistorySerializer(workflow_history)
        return Response(serializer.data)
