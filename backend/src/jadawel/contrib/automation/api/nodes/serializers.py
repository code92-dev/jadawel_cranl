from django.utils.functional import lazy

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from jadawel.api.services.serializers import (
    PolymorphicServiceRequestSerializer,
    PolymorphicServiceSerializer,
)
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.nodes.types import NodePosition
from jadawel.core.formula.serializers import FormulaSerializerField


class AutomationNodeSerializer(serializers.ModelSerializer):
    """Basic automation node serializer."""

    type = serializers.SerializerMethodField(help_text="The automation node type.")
    service = PolymorphicServiceSerializer(
        help_text="The service associated with this automation node."
    )
    retry_condition = FormulaSerializerField(
        help_text=AutomationNode._meta.get_field("retry_condition").help_text
    )

    @extend_schema_field(OpenApiTypes.STR)
    def get_type(self, instance):
        return automation_node_type_registry.get_by_model(instance.specific_class).type

    class Meta:
        model = AutomationNode
        fields = (
            "id",
            "label",
            "on_failure",
            "max_retries",
            "retry_condition",
            "service",
            "workflow",
            "type",
        )

        extra_kwargs = {
            "id": {"read_only": True},
            "workflow_id": {"read_only": True},
            "type": {"read_only": True},
        }


class CreateAutomationNodeSerializer(serializers.ModelSerializer):
    type = serializers.ChoiceField(
        choices=lazy(automation_node_type_registry.get_types, list)(),
        required=True,
        help_text="The type of the automation node",
    )
    reference_node_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="If provided, creates the node relative to the node with the "
        "given id.",
    )
    position = serializers.ChoiceField(
        choices=NodePosition.choices,
        required=False,
        allow_blank=True,
        help_text="The position of the new node relative to the reference node.",
    )
    output = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="The unique ID of the branch this node is an output for.",
    )

    class Meta:
        model = AutomationNode
        fields = (
            "id",
            "type",
            "reference_node_id",
            "position",
            "output",
        )


class UpdateAutomationNodeSerializer(serializers.ModelSerializer):
    service = PolymorphicServiceRequestSerializer(
        required=False, help_text="The service associated with this automation node."
    )
    # The error policy is dropped for the node types that don't have one, because
    # it isn't in their `allowed_fields`.
    retry_condition = FormulaSerializerField(
        help_text=AutomationNode._meta.get_field("retry_condition").help_text
    )

    class Meta:
        model = AutomationNode
        fields = (
            "label",
            "on_failure",
            "max_retries",
            "retry_condition",
            "service",
        )


class ReplaceAutomationNodeSerializer(serializers.Serializer):
    new_type = serializers.ChoiceField(
        choices=lazy(automation_node_type_registry.get_types, list)(),
        required=True,
        help_text="The type of the new automation node",
    )


class MoveAutomationNodeSerializer(serializers.Serializer):
    reference_node_id = serializers.IntegerField(
        required=False,
        help_text="The reference node.",
    )
    position = serializers.ChoiceField(
        choices=NodePosition.choices,
        required=False,
        allow_blank=True,
        help_text="The new position relative to the reference node.",
    )
    output = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="The new output.",
    )
