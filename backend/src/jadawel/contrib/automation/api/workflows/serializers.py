from django.contrib.contenttypes.models import ContentType

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from jadawel.api.pagination import PageNumberPagination
from jadawel.contrib.automation.models import (
    AutomationHistory,
    AutomationNodeHistory,
    AutomationWorkflow,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.workflows.constants import (
    ALLOW_TEST_RUN_MINUTES,
    WorkflowState,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler


class AutomationWorkflowSerializer(serializers.ModelSerializer):
    published_on = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    published_trigger_type = serializers.SerializerMethodField(
        help_text="The type of the node the published version starts with, if there is "
        "one."
    )
    notification_recipient_ids = serializers.SerializerMethodField()

    class Meta:
        model = AutomationWorkflow
        fields = (
            "id",
            "name",
            "order",
            "automation_id",
            "allow_test_run_until",
            "simulate_until_node_id",
            "published_on",
            "state",
            "published_trigger_type",
            "graph",
            "notification_recipient_ids",
        )
        extra_kwargs = {
            "id": {"read_only": True},
            "automation_id": {"read_only": True},
            "published_on": {"read_only": True},
            "order": {"help_text": "Lowest first."},
        }

    @extend_schema_field(OpenApiTypes.STR)
    def get_published_on(self, obj):
        try:
            # Set by `AutomationWorkflowHandler.annotate_published_workflow_data` when
            # many workflows are serialized at once.
            published_on = obj.published_workflow_created_on
        except AttributeError:
            published_workflow = AutomationWorkflowHandler().get_published_workflow(obj)
            published_on = published_workflow.created_on if published_workflow else None
        return str(published_on) if published_on else None

    @extend_schema_field(OpenApiTypes.STR)
    def get_state(self, obj):
        try:
            # Set by `AutomationWorkflowHandler.annotate_published_workflow_data` when
            # many workflows are serialized at once.
            state = obj.published_workflow_state
        except AttributeError:
            published_workflow = AutomationWorkflowHandler().get_published_workflow(obj)
            state = published_workflow.state if published_workflow else None
        return state if state is not None else WorkflowState.DRAFT

    @extend_schema_field(OpenApiTypes.STR)
    def get_published_trigger_type(self, obj):
        try:
            # Set by `AutomationWorkflowHandler.annotate_published_workflow_data` when
            # many workflows are serialized at once.
            content_type_id = obj.published_workflow_trigger_content_type
        except AttributeError:
            published_workflow = AutomationWorkflowHandler().get_published_workflow(obj)
            trigger = published_workflow and published_workflow.get_trigger()
            return trigger.get_type().type if trigger else None
        if content_type_id is None:
            return None
        model = ContentType.objects.get_for_id(content_type_id).model_class()
        # After going back to an older version, the model can be unknown.
        return model and automation_node_type_registry.get_by_model(model).type

    @extend_schema_field(serializers.ListField(child=serializers.IntegerField()))
    def get_notification_recipient_ids(self, obj):
        """
        Use the prefetched recipients.
        """

        return sorted((recipient.id for recipient in obj.notification_recipients.all()))


class CreateAutomationWorkflowSerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationWorkflow
        fields = ("name",)


class UpdateAutomationWorkflowSerializer(serializers.ModelSerializer):
    allow_test_run = serializers.BooleanField(
        required=False,
        help_text=(
            "If provided, enables the workflow to be triggerable for the next "
            f"{ALLOW_TEST_RUN_MINUTES} minutes."
        ),
    )
    notification_recipient_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text=(
            "The user IDs of the workspace members that should receive "
            "notifications related to this workflow."
        ),
    )

    class Meta:
        model = AutomationWorkflow
        fields = (
            "name",
            "allow_test_run",
            "state",
            "notification_recipient_ids",
        )
        extra_kwargs = {
            "name": {"required": False},
        }


class OrderAutomationWorkflowsSerializer(serializers.Serializer):
    workflow_ids = serializers.ListField(
        child=serializers.IntegerField(),
        help_text=(
            "The ids of the workflows in the order they are supposed to be set in."
        ),
    )


class AutomationHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationHistory
        fields = (
            "id",
            "started_on",
            "completed_on",
            "message",
            "message_details",
            "status",
        )


class AutomationNodeHistorySerializer(AutomationHistorySerializer):
    parent_node_id = serializers.SerializerMethodField()
    iteration = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    node_type = serializers.SerializerMethodField()
    node_label = serializers.SerializerMethodField()

    class Meta:
        model = AutomationNodeHistory
        fields = AutomationHistorySerializer.Meta.fields + (
            "workflow_history",
            "node",
            "node_type",
            "node_label",
            "attempt",
            "resume_at",
            "parent_node_id",
            "iteration",
            "result",
        )

    def _get_first_node_result(self, obj):
        results = obj.node_results.all()
        return results[0] if results else None

    @extend_schema_field(OpenApiTypes.STR)
    def get_node_type(self, obj):
        return obj.node.get_type().type

    @extend_schema_field(OpenApiTypes.STR)
    def get_node_label(self, obj):
        return obj.node.label

    @extend_schema_field(OpenApiTypes.INT)
    def get_parent_node_id(self, obj):
        parent_nodes = obj.node.get_parent_nodes()
        if not parent_nodes:
            return None
        return parent_nodes[-1].id

    @extend_schema_field(OpenApiTypes.INT)
    def get_iteration(self, obj):
        result = self._get_first_node_result(obj)
        # A node that is still running or waiting has no result yet.
        path = result.iteration_path if result else obj.iteration_path
        if path:
            return int(path.rsplit(".", 1)[-1])

        return 0 if result else None

    def get_result(self, obj):
        result = self._get_first_node_result(obj)
        return result.result if result else {}


class AutomationWorkflowHistorySerializer(AutomationHistorySerializer):
    node_histories = AutomationNodeHistorySerializer(read_only=True, many=True)

    class Meta:
        model = AutomationWorkflowHistory
        fields = AutomationHistorySerializer.Meta.fields + (
            "is_test_run",
            "event_payload",
            "simulate_until_node",
            "cancellation_requested_on",
            "node_histories",
        )


class AutomationWorkflowHistorySummarySerializer(AutomationHistorySerializer):
    """A run in the list of runs, without its steps."""

    node_history_count = serializers.IntegerField(
        help_text="How many steps the run has. They have their own endpoint."
    )
    is_waiting = serializers.BooleanField(
        help_text="Whether a step of the run is waiting. A run that failed can be too."
    )

    class Meta:
        model = AutomationWorkflowHistory
        fields = AutomationHistorySerializer.Meta.fields + (
            "is_test_run",
            "cancellation_requested_on",
            "node_history_count",
            "is_waiting",
        )


class AutomationNodeHistoryResultSerializer(serializers.Serializer):
    result = serializers.JSONField(help_text="What the step returned.")


class AutomationWorkflowHistoryQueryParamsSerializer(serializers.Serializer):
    node_histories = serializers.BooleanField(required=False, default=True)


class AutomationWorkflowHistoryPagination(PageNumberPagination):
    def get_paginated_response(self, data, *, success_count: int, fail_count: int):
        response = super().get_paginated_response(data)
        response.data["success_count"] = success_count
        response.data["fail_count"] = fail_count
        return response
