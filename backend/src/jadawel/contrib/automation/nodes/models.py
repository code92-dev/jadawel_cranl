from typing import Iterable

from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Manager

from jadawel.contrib.automation.nodes.constants import (
    AUTOMATION_NODE_DEFAULT_RETRIES,
    AUTOMATION_NODE_MAX_RETRIES,
    AUTOMATION_NODE_MIN_RETRIES,
    AutomationNodeOnFailure,
)
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.core.formula.field import FormulaField
from jadawel.core.mixins import (
    CreatedAndUpdatedOnMixin,
    HierarchicalModelMixin,
    PolymorphicContentTypeMixin,
    TrashableModelMixin,
    WithRegistry,
)
from jadawel.core.services.models import Service


def get_default_node_content_type():
    return ContentType.objects.get_for_model(AutomationNode)


class AutomationNodeTrashManager(models.Manager):
    """
    Manager for the AutomationNode model.

    Ensure all trashed relations are excluded from the default queryset.
    """

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .exclude(
                models.Q(trashed=True)
                | models.Q(workflow__trashed=True)
                | models.Q(workflow__automation__trashed=True)
                | models.Q(workflow__automation__workspace__trashed=True)
            )
        )


class AutomationNode(
    TrashableModelMixin,
    PolymorphicContentTypeMixin,
    CreatedAndUpdatedOnMixin,
    HierarchicalModelMixin,
    WithRegistry,
):
    """
    This model represents an Automation Workflow's Node.

    The Node is the basic constituent of a workflow. Each workflow will
    typically have a Trigger Node and one or more Action Nodes.
    """

    label = models.CharField(
        blank=True,
        default="",
        db_default="",
        max_length=75,
        help_text="A label to use when displaying this node in a graph.",
    )
    content_type = models.ForeignKey(
        ContentType,
        verbose_name="content type",
        related_name="automation_workflow_node_content_types",
        on_delete=models.SET(get_default_node_content_type),
    )
    workflow = models.ForeignKey(
        AutomationWorkflow,
        on_delete=models.CASCADE,
        related_name="automation_workflow_nodes",
    )
    service = models.OneToOneField(
        Service,
        help_text="The service which this node is associated with.",
        related_name="automation_workflow_node",
        on_delete=models.CASCADE,
    )
    on_failure = models.CharField(
        choices=AutomationNodeOnFailure.choices,
        default=AutomationNodeOnFailure.STOP,
        db_default=AutomationNodeOnFailure.STOP,
        max_length=16,
        help_text="What happens when this node fails: stop, or retry the node first.",
    )
    max_retries = models.PositiveSmallIntegerField(
        default=AUTOMATION_NODE_DEFAULT_RETRIES,
        db_default=AUTOMATION_NODE_DEFAULT_RETRIES,
        validators=[
            MinValueValidator(AUTOMATION_NODE_MIN_RETRIES),
            MaxValueValidator(AUTOMATION_NODE_MAX_RETRIES),
        ],
        help_text="How many times the node is dispatched again after its first "
        "attempt failed. Only used when on_failure is retry.",
    )
    retry_condition = FormulaField(
        default="",
        db_default="",
        help_text="A formula that can read the result of this node through the "
        "`current_node` data provider. When it's true the attempt counts as failed. "
        "Empty means there is no condition.",
    )

    objects = AutomationNodeTrashManager()
    objects_and_trash = Manager()

    class Meta:
        ordering = ("id",)

    @staticmethod
    def get_type_registry():
        from jadawel.contrib.automation.nodes.registries import (
            automation_node_type_registry,
        )

        return automation_node_type_registry

    def get_parent(self):
        return self.workflow

    def get_label(self):
        if self.label:
            return self.label
        else:
            return self.get_type().type

    def get_previous_nodes(self):
        """
        Returns the nodes before the current node. A previous node can be a
        `previous node` or a `parent node`.
        """

        return [
            position[0]
            for position in self.workflow.get_graph().get_previous_positions(self)
        ]

    def get_previous_service_outputs(self):
        """
        Returns the list of edge UIDs to choose to get to this node from the first node.
        """

        previous_positions = self.workflow.get_graph().get_previous_positions(self)

        return {node.service_id: str(out) for [node, _, out] in previous_positions}

    def get_parent_nodes(self):
        """
        Returns the ancestors of this node which are the container nodes that contain
        the current node instance.
        """

        return [
            position[0]
            for position in self.workflow.get_graph().get_previous_positions(self)
            if position[1] == "child"
        ]

    def get_next_nodes(
        self, output_uid: str | None = None
    ) -> Iterable["AutomationNode"]:
        """
        Returns all nodes which directly follow this node in the workflow.
        A list of nodes is returned as there can be multiple nodes that follow this one,
        for example when there are multiple branches in the workflow.

        :param output_uid: filter nodes only for this output uid.
        """

        return self.workflow.get_graph().get_next_nodes(self, output_uid)

    def get_children(self):
        """
        Returns the direct children of this node if any.
        """

        from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler

        return AutomationNodeHandler().get_children(self)


class AutomationActionNode(AutomationNode):
    class Meta:
        abstract = True


class AutomationTriggerNode(AutomationNode):
    class Meta:
        abstract = True


class LocalJadawelRowsCreatedTriggerNode(AutomationTriggerNode): ...


class LocalJadawelRowsUpdatedTriggerNode(AutomationTriggerNode): ...


class LocalJadawelRowsDeletedTriggerNode(AutomationTriggerNode): ...


class CorePeriodicTriggerNode(AutomationTriggerNode): ...


class CoreHTTPTriggerNode(AutomationTriggerNode): ...


class CoreInboundEmailTriggerNode(AutomationTriggerNode): ...


class LocalJadawelCreateRowActionNode(AutomationActionNode): ...


class LocalJadawelUpdateRowActionNode(AutomationActionNode): ...


class LocalJadawelCreateRowsActionNode(AutomationActionNode): ...


class LocalJadawelUpdateRowsActionNode(AutomationActionNode): ...


class LocalJadawelDeleteRowActionNode(AutomationActionNode): ...


class LocalJadawelGetRowActionNode(AutomationActionNode): ...


class LocalJadawelListRowsActionNode(AutomationActionNode): ...


class LocalJadawelAggregateRowsActionNode(AutomationActionNode): ...


class CoreHTTPRequestActionNode(AutomationActionNode): ...


class CoreSMTPEmailActionNode(AutomationActionNode): ...


class CoreRouterActionNode(AutomationActionNode): ...


class CoreIteratorActionNode(AutomationActionNode): ...


class CoreWaitActionNode(AutomationActionNode): ...


class CoreGotoActionNode(AutomationActionNode): ...


class CoreStartWorkflowActionNode(AutomationActionNode): ...


class CoreResponseActionNode(AutomationActionNode): ...


class AIAgentActionNode(AutomationActionNode): ...


class SlackWriteMessageActionNode(AutomationActionNode): ...
