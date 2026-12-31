from typing import Any, Callable, Dict, Iterable, Optional

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import router, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from celery.exceptions import SoftTimeLimitExceeded
from loguru import logger

from arabase.run_messages import message_of, run_message
from jadawel.contrib.automation.automation_dispatch_context import (
    AutomationDispatchContext,
)
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.nodes.exceptions import (
    AutomationNodeFirstNodeMustBeTrigger,
    AutomationNodeMisconfiguredService,
    AutomationNodeNotDeletable,
    AutomationNodeNotMovable,
    AutomationNodeNotReplaceable,
    AutomationNodeRunLimitExceeded,
    AutomationNodeTriggerAlreadyExists,
    AutomationNodeTriggerMustBeFirstNode,
)
from jadawel.contrib.automation.nodes.goto import (
    check_goto_destination,
    get_goto_destination,
    import_goto_destination,
)
from jadawel.contrib.automation.nodes.models import (
    AIAgentActionNode,
    AutomationNode,
    AutomationTriggerNode,
    CoreGotoActionNode,
    CoreHTTPRequestActionNode,
    CoreHTTPTriggerNode,
    CoreInboundEmailTriggerNode,
    CoreIteratorActionNode,
    CorePeriodicTriggerNode,
    CoreResponseActionNode,
    CoreRouterActionNode,
    CoreSMTPEmailActionNode,
    CoreStartWorkflowActionNode,
    CoreWaitActionNode,
    LocalJadawelAggregateRowsActionNode,
    LocalJadawelCreateRowActionNode,
    LocalJadawelCreateRowsActionNode,
    LocalJadawelDeleteRowActionNode,
    LocalJadawelGetRowActionNode,
    LocalJadawelListRowsActionNode,
    LocalJadawelRowsCreatedTriggerNode,
    LocalJadawelRowsDeletedTriggerNode,
    LocalJadawelRowsUpdatedTriggerNode,
    LocalJadawelUpdateRowActionNode,
    LocalJadawelUpdateRowsActionNode,
    SlackWriteMessageActionNode,
)
from jadawel.contrib.automation.nodes.registries import AutomationNodeType
from jadawel.contrib.automation.nodes.types import NodePositionType
from jadawel.contrib.automation.workflows.chain import check_chain_length
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.exceptions import (
    AutomationWorkflowChainTooLong,
)
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.contrib.integrations.ai.service_types import AIAgentServiceType
from jadawel.contrib.integrations.core.inbound_email import (
    is_inbound_email_configured,
)
from jadawel.contrib.integrations.core.service_types import (
    CoreGotoServiceType,
    CoreHTTPRequestServiceType,
    CoreHTTPTriggerServiceType,
    CoreInboundEmailTriggerServiceType,
    CoreIteratorServiceType,
    CorePeriodicServiceType,
    CoreResponseServiceType,
    CoreRouterServiceType,
    CoreSMTPEmailServiceType,
    CoreStartWorkflowServiceType,
    CoreWaitServiceType,
)
from jadawel.contrib.integrations.local_jadawel.many_rows import (
    LocalJadawelCreateRowsServiceType,
    LocalJadawelUpdateRowsServiceType,
)
from jadawel.contrib.integrations.local_jadawel.service_types import (
    LocalJadawelAggregateRowsUserServiceType,
    LocalJadawelDeleteRowServiceType,
    LocalJadawelGetRowUserServiceType,
    LocalJadawelListRowsUserServiceType,
    LocalJadawelRowsCreatedServiceType,
    LocalJadawelRowsDeletedServiceType,
    LocalJadawelRowsUpdatedServiceType,
    LocalJadawelUpsertRowServiceType,
)
from jadawel.contrib.integrations.slack.service_types import (
    SlackWriteMessageServiceType,
)
from jadawel.core.formula.types import (
    JADAWEL_FORMULA_MODE_RAW,
    JadawelFormulaObject,
)
from jadawel.core.registry import Instance
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
)
from jadawel.core.services.models import Service
from jadawel.core.services.registries import service_type_registry
from jadawel.core.services.types import DispatchResult
from jadawel.core.utils import exception_capturer


class AutomationNodeActionNodeType(AutomationNodeType):
    is_workflow_action = True

    # Set to False by the types that would only fail in the same way again.
    has_error_policy = True
    simple_formula_fields = ["retry_condition"]

    @property
    def allowed_fields(self):
        return super().allowed_fields + self.error_policy_fields

    def before_create(self, workflow, reference_node, position, output):
        if reference_node is None:
            raise AutomationNodeFirstNodeMustBeTrigger()

    def before_move(self, node, reference_node, position, output):
        if reference_node is None:
            raise AutomationNodeFirstNodeMustBeTrigger()


class ContainerNodeTypeMixin:
    is_container = True

    def before_delete(self, node: "ContainerNodeTypeMixin"):
        if node.workflow.get_graph().get_children(node):
            raise AutomationNodeNotDeletable(
                "Container nodes cannot be deleted if they "
                "have one or more children nodes associated with them."
            )

    def before_replace(self, node: "ContainerNodeTypeMixin", new_node_type: Instance):
        if node.workflow.get_graph().get_children(node):
            raise AutomationNodeNotReplaceable(
                "Container nodes cannot be replaced if they "
                "have one or more children nodes associated with them."
            )

        super().before_replace(node, new_node_type)

    def before_move(
        self,
        node: "ContainerNodeTypeMixin",
        reference_node: AutomationNode | None,
        position: NodePositionType,
        output: str,
    ):
        """
        Check the container node is not moved inside itself.
        """

        if node in reference_node.get_parent_nodes():
            raise AutomationNodeNotMovable(
                "A container node cannot be moved inside itself"
            )

        super().before_move(node, reference_node, position, output)


class LocalJadawelUpsertRowNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_upsert_row"
    compat_type = "upsert_row"
    service_type = LocalJadawelUpsertRowServiceType.type

    def get_pytest_params(self, pytest_data_fixture) -> Dict[str, int]:
        service = pytest_data_fixture.create_local_jadawel_upsert_row_service()
        return {"service": service}


class LocalJadawelCreateRowNodeType(LocalJadawelUpsertRowNodeType):
    type = "local_jadawel_create_row"
    compat_type = "create_row"
    model_class = LocalJadawelCreateRowActionNode


class LocalJadawelUpdateRowNodeType(LocalJadawelUpsertRowNodeType):
    type = "local_jadawel_update_row"
    compat_type = "update_row"
    model_class = LocalJadawelUpdateRowActionNode


class LocalJadawelCreateRowsNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_create_rows"
    model_class = LocalJadawelCreateRowsActionNode
    service_type = LocalJadawelCreateRowsServiceType.type
    # The rows would be added twice.
    supports_retry_condition = False


class LocalJadawelUpdateRowsNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_update_rows"
    model_class = LocalJadawelUpdateRowsActionNode
    service_type = LocalJadawelUpdateRowsServiceType.type
    supports_retry_condition = False


class LocalJadawelDeleteRowNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_delete_row"
    compat_type = "delete_row"
    model_class = LocalJadawelDeleteRowActionNode
    service_type = LocalJadawelDeleteRowServiceType.type


class LocalJadawelGetRowNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_get_row"
    compat_type = "get_row"
    model_class = LocalJadawelGetRowActionNode
    service_type = LocalJadawelGetRowUserServiceType.type


class LocalJadawelListRowsNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_list_rows"
    compat_type = "list_rows"
    model_class = LocalJadawelListRowsActionNode
    service_type = LocalJadawelListRowsUserServiceType.type


class LocalJadawelAggregateRowsNodeType(AutomationNodeActionNodeType):
    type = "local_jadawel_aggregate_rows"
    compat_type = "aggregate_rows"
    model_class = LocalJadawelAggregateRowsActionNode
    service_type = LocalJadawelAggregateRowsUserServiceType.type


class CoreHttpRequestNodeType(AutomationNodeActionNodeType):
    type = "http_request"
    model_class = CoreHTTPRequestActionNode
    service_type = CoreHTTPRequestServiceType.type


class CoreIteratorNodeType(ContainerNodeTypeMixin, AutomationNodeActionNodeType):
    type = "iterator"
    model_class = CoreIteratorActionNode
    service_type = CoreIteratorServiceType.type

    # It only fails when its source isn't a list, and it still isn't one on a retry.
    has_error_policy = False


class CoreGotoNodeType(AutomationNodeActionNodeType):
    type = "goto"
    model_class = CoreGotoActionNode
    service_type = CoreGotoServiceType.type

    # It only fails on its condition or its destination, which stay the same.
    has_error_policy = False

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: AutomationNode = None,
    ) -> Dict[str, Any]:
        service_values = values.get("service") or {}
        destination_id = service_values.get("destination_service_id")
        if destination_id is not None:
            if instance is None:
                raise AutomationNodeMisconfiguredService(
                    "The step to go back to can only be chosen once this step exists."
                )
            destination = get_goto_destination(instance.workflow, destination_id)
            if (
                destination is None
                and AutomationNode.objects_and_trash.filter(
                    workflow_id=instance.workflow_id, service_id=destination_id
                ).exists()
            ):
                # An undo of a change to this step can come after the destination was
                # deleted.
                service_values = {**service_values, "destination_service_id": None}
                values = {**values, "service": service_values}
            else:
                check_goto_destination(instance, destination)

        return super().prepare_values(values, user, instance)

    def after_import(self, node: CoreGotoActionNode, id_mapping: Dict[str, Any]):
        import_goto_destination(node, id_mapping)

    def dispatch(
        self,
        automation_node: CoreGotoActionNode,
        dispatch_context: AutomationDispatchContext,
    ) -> DispatchResult:
        result = super().dispatch(automation_node, dispatch_context)
        if result.destination_service_id is None:
            return result

        if dispatch_context.simulate_until_node:
            # A simulation goes straight to the simulated node.
            result.destination_service_id = None
            return result

        destination = get_goto_destination(
            automation_node.workflow, result.destination_service_id
        )
        try:
            check_goto_destination(automation_node, destination)
        except AutomationNodeMisconfiguredService as e:
            raise ServiceImproperlyConfiguredDispatchException(message_of(e)) from e

        if not AutomationHistoryHandler().count_jump(dispatch_context.history):
            raise AutomationNodeRunLimitExceeded(
                run_message(
                    "too_many_jumps",
                    "The run was stopped because it went back to an earlier step more "
                    "than {count} times.",
                    count=settings.AUTOMATION_MAX_JUMPS_PER_RUN,
                )
            )

        return result


class CoreStartWorkflowNodeType(AutomationNodeActionNodeType):
    type = "start_workflow"
    model_class = CoreStartWorkflowActionNode
    service_type = CoreStartWorkflowServiceType.type
    supports_retry_condition = False

    def dispatch(
        self,
        automation_node: CoreStartWorkflowActionNode,
        dispatch_context: AutomationDispatchContext,
    ) -> DispatchResult:
        try:
            check_chain_length()
        except AutomationWorkflowChainTooLong as e:
            raise AutomationNodeRunLimitExceeded(message_of(e)) from e

        return super().dispatch(automation_node, dispatch_context)


class CoreWaitNodeType(AutomationNodeActionNodeType):
    type = "wait"
    model_class = CoreWaitActionNode
    service_type = CoreWaitServiceType.type

    # It only fails on its formula, and the data it reads doesn't change.
    has_error_policy = False


class CoreSMTPEmailNodeType(AutomationNodeActionNodeType):
    type = "smtp_email"
    model_class = CoreSMTPEmailActionNode
    service_type = CoreSMTPEmailServiceType.type


class CoreResponseNodeType(AutomationNodeActionNodeType):
    type = "response"
    model_class = CoreResponseActionNode
    service_type = CoreResponseServiceType.type

    # It only fails on its formulas, and the data they read doesn't change.
    has_error_policy = False

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: AutomationNode = None,
    ) -> Dict[str, Any]:
        """Default new response nodes to a raw 204 status-code formula."""

        if instance is None:
            service_values = values.get("service") or {}
            values = {
                **values,
                "service": {
                    "status_code": JadawelFormulaObject.create(
                        "204", mode=JADAWEL_FORMULA_MODE_RAW
                    ),
                    **service_values,
                },
            }
        return super().prepare_values(values, user, instance)


class AIAgentActionNodeType(AutomationNodeActionNodeType):
    type = "ai_agent"
    model_class = AIAgentActionNode
    service_type = AIAgentServiceType.type


class CoreRouterActionNodeType(AutomationNodeActionNodeType):
    type = "router"
    model_class = CoreRouterActionNode
    service_type = CoreRouterServiceType.type

    # It only fails on its conditions, and the data they read doesn't change.
    has_error_policy = False

    def has_node_on_edge(self, node: CoreRouterActionNode) -> bool:
        """
        Given a router node, this method returns whether one of its edges has a node.

        :param node: The router node instance.
        """

        for edge_uid in node.service.get_type().get_edges(node.service.specific).keys():
            if edge_uid != "" and node.workflow.get_graph().get_next_nodes(
                node, edge_uid
            ):
                return True

        return False

    def before_delete(self, node: CoreRouterActionNode):
        if self.has_node_on_edge(node):
            raise AutomationNodeNotDeletable(
                "Router nodes cannot be deleted if they "
                "have one or more output nodes associated with them."
            )

        super().before_delete(node)

    def before_replace(self, node: CoreRouterActionNode, new_node_type: Instance):
        if self.has_node_on_edge(node):
            raise AutomationNodeNotReplaceable(
                "Router nodes cannot be replaced if they "
                "have one or more output nodes associated with them."
            )

        super().before_replace(node, new_node_type)

    def before_move(
        self,
        node: AutomationTriggerNode,
        reference_node: AutomationNode | None,
        position: NodePositionType,
        output: str,
    ):
        """
        Check the container node is not moved inside it self.
        """

        if self.has_node_on_edge(node):
            raise AutomationNodeNotMovable(
                "Router nodes cannot be moved if they "
                "have one or more output nodes associated with them."
            )

        super().before_move(node, reference_node, position, output)

    def after_create(self, node: CoreRouterActionNode):
        """
        After a router node is created, this method will create
        an initial edge for the user to start with.

        :param node: The router node instance that was just created.
        """

        if not len(node.service.edges.all()):
            node.service.edges.create(label=_("Branch"))

    def prepare_values(
        self,
        values: Dict[str, Any],
        user: AbstractUser,
        instance: AutomationNode = None,
    ) -> Dict[str, Any]:
        """
        Before updating a router node's service, this method is called to allow us to
        check if one or more edges have been removed. If so, we need to verify that
        there are no automation node outputs pointing to those edges. If there are,
        then an exception is raised to prevent the update.

        :param values: The values to prepare for the router node.
        :param user: The user performing the action.
        :param instance: The current instance of the router node.
        :return: The prepared values for the router node.
        """

        service_values = values.get("service", {})
        if instance and "edges" in service_values:
            prepared_uids = [
                str(edge["uid"]) for edge in service_values.get("edges", [])
            ]
            service = instance.service.specific
            persisted_uids = [str(edge.uid) for edge in service.edges.only("uid")]
            removed_uids = list(set(persisted_uids) - set(prepared_uids))

            for removed_uid in removed_uids:
                if instance.workflow.get_graph().get_node_at_position(
                    instance, "south", removed_uid
                ):
                    raise AutomationNodeMisconfiguredService(
                        "One or more branches have been removed from the router node, "
                        "but they still point to output nodes. These nodes must be "
                        "trashed before the router can be updated."
                    )

        return super().prepare_values(values, user, instance)


class AutomationNodeTriggerType(AutomationNodeType):
    is_workflow_trigger = True

    def after_register(self):
        service_type_registry.get(self.service_type).start_listening(self.on_event)
        return super().after_register()

    def before_unregister(self):
        service_type_registry.get(self.service_type).stop_listening()
        return super().before_unregister()

    def before_create(
        self,
        workflow: AutomationWorkflow,
        reference_node: AutomationNode,
        position: str,
        output: str,
    ):
        if workflow.get_graph().get_node_at_position(None, "south", ""):
            raise AutomationNodeTriggerAlreadyExists()

        if reference_node is not None:
            raise AutomationNodeTriggerMustBeFirstNode()

    def before_delete(self, node: AutomationNode):
        if node.workflow.get_graph().get_next_nodes(node):
            raise AutomationNodeNotDeletable(
                "Trigger nodes cannot be deleted if they are followed nodes."
            )

    def before_move(
        self,
        node: AutomationTriggerNode,
        reference_node: AutomationNode | None,
        position: NodePositionType,
        output: str,
    ):
        raise AutomationNodeNotMovable("Trigger nodes cannot be moved.")

    def on_event(
        self,
        services: Iterable[Service],
        event_payload: Dict | None | Callable = None,
        user: Optional[AbstractUser] = None,
        isolate_failures: bool = False,
    ):
        """
        Starts the workflow of every trigger whose service the event applies to.

        :param services: The services the event applies to.
        :param event_payload: The event payload, or a callable returning the payload
            for a given service.
        :param user: The user who caused the event, if any.
        :param isolate_failures: Whether a workflow that fails to start is rolled
            back and skipped, so that the other workflows still start. Otherwise the
            failure is raised.
        :return: The histories of the started workflows.
        """

        triggers = list(
            self.model_class.objects.filter(
                service__in=services,
            )
            .using(router.db_for_write(self.model_class))
            .filter(
                Q(
                    Q(workflow__state=WorkflowState.LIVE)
                    | Q(workflow__allow_test_run_until__gte=timezone.now())
                    | Q(workflow__simulate_until_node__isnull=False)
                ),
            )
            # A published automation has no workspace of its own, so it isn't
            # excluded by the trash manager when what it was published from is
            # trashed.
            .exclude(
                Q(workflow__automation__published_from__trashed=True)
                | Q(workflow__automation__published_from__automation__trashed=True)
                | Q(
                    workflow__automation__published_from__automation__workspace__trashed=True
                )
            )
            .select_related("workflow__automation__workspace")
        )

        # For perf reasons, store the trigger<->service relationship.
        service_map = {service.id: service for service in services}

        histories = []
        for trigger in triggers:
            service = service_map[trigger.service_id]
            history = (
                self._start_workflow_in_savepoint(trigger, service, event_payload)
                if isolate_failures
                else self._start_workflow(trigger, service, event_payload)
            )
            if history is not None:
                histories.append(history)

        return histories

    def _start_workflow_in_savepoint(
        self,
        trigger: AutomationTriggerNode,
        service: Service,
        event_payload: Dict | None | Callable = None,
    ):
        """
        Starts the workflow of one trigger in a savepoint. If it fails, everything it
        did is rolled back and the failure is logged rather than raised.
        """

        try:
            with transaction.atomic():
                return self._start_workflow(trigger, service, event_payload)
        except SoftTimeLimitExceeded:
            # The task is out of time, so it must stop rather than carry on with the
            # next trigger until the hard time limit kills it.
            raise
        except Exception as e:
            logger.exception(
                "Could not start workflow {} from trigger {}.",
                trigger.workflow_id,
                trigger.id,
            )
            exception_capturer(e)
            return None

    def _start_workflow(
        self,
        trigger: AutomationTriggerNode,
        service: Service,
        event_payload: Dict | None | Callable = None,
    ):
        """Starts the workflow of one trigger that the event applies to."""

        from jadawel.contrib.automation.workflows.handler import (
            AutomationWorkflowHandler,
        )

        # If we've received a callable payload, call it with the specific service,
        # this can give us a payload that is specific to the trigger's service.
        service_payload = (
            event_payload(service) if callable(event_payload) else event_payload
        )

        workflow = trigger.workflow
        history = AutomationWorkflowHandler().async_start_workflow(
            workflow,
            service_payload,
        )

        # We don't want subsequent events to trigger a new test run
        AutomationWorkflowHandler().reset_workflow_temporary_states(workflow)

        return history


class LocalJadawelRowsCreatedNodeTriggerType(AutomationNodeTriggerType):
    type = "local_jadawel_rows_created"
    compat_type = "rows_created"
    model_class = LocalJadawelRowsCreatedTriggerNode
    service_type = LocalJadawelRowsCreatedServiceType.type


class LocalJadawelRowsUpdatedNodeTriggerType(AutomationNodeTriggerType):
    type = "local_jadawel_rows_updated"
    compat_type = "rows_updated"
    model_class = LocalJadawelRowsUpdatedTriggerNode
    service_type = LocalJadawelRowsUpdatedServiceType.type


class LocalJadawelRowsDeletedNodeTriggerType(AutomationNodeTriggerType):
    type = "local_jadawel_rows_deleted"
    compat_type = "rows_deleted"
    model_class = LocalJadawelRowsDeletedTriggerNode
    service_type = LocalJadawelRowsDeletedServiceType.type


class CorePeriodicTriggerNodeType(
    AutomationNodeTriggerType,
):
    type = "periodic"
    model_class = CorePeriodicTriggerNode
    service_type = CorePeriodicServiceType.type


class CoreHTTPTriggerNodeType(AutomationNodeTriggerType):
    type = "http_trigger"
    model_class = CoreHTTPTriggerNode
    service_type = CoreHTTPTriggerServiceType.type


class CoreInboundEmailTriggerNodeType(AutomationNodeTriggerType):
    type = "email_trigger"
    model_class = CoreInboundEmailTriggerNode
    service_type = CoreInboundEmailTriggerServiceType.type

    def is_deactivated(self, workspace) -> bool:
        # Instance-wide (the workspace is irrelevant): the trigger is withheld
        # until the domain, the webhook secret and the receiver URL are all
        # configured. See `is_inbound_email_configured` for why each matters.
        return not is_inbound_email_configured()


class SlackWriteMessageActionNodeType(AutomationNodeActionNodeType):
    type = "slack_write_message"
    model_class = SlackWriteMessageActionNode
    service_type = SlackWriteMessageServiceType.type
