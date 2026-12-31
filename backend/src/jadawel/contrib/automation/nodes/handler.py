import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Type, Union

from django.conf import settings
from django.core.files.storage import Storage
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone, translation
from django.utils.dateparse import parse_datetime

from celery.canvas import Signature, chain, group
from loguru import logger
from opentelemetry import trace

from arabase.run_messages import (
    message_fields,
    message_of,
    run_message,
    stored_message,
)
from jadawel.contrib.automation.automation_dispatch_context import (
    AutomationDispatchContext,
)
from jadawel.contrib.automation.constants import IMPORT_SERIALIZED_IMPORTING
from jadawel.contrib.automation.formula_importer import import_formula
from jadawel.contrib.automation.history.constants import HistoryStatusChoices
from jadawel.contrib.automation.history.exceptions import (
    AutomationWorkflowHistoryDoesNotExist,
)
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.models import AutomationWorkflow
from jadawel.contrib.automation.nodes.constants import (
    AUTOMATION_NODE_RETRY_COUNTDOWNS,
    AUTOMATION_RETRIED_NODE_OVERDUE_SECONDS,
    AUTOMATION_WAITING_NODE_MAX_COUNTDOWN_SECONDS,
    AUTOMATION_WAITING_NODE_OVERDUE_SECONDS,
    AUTOMATION_WAITING_NODE_REQUEUE_INTERVAL_SECONDS,
    AutomationNodeOnFailure,
)
from jadawel.contrib.automation.nodes.exceptions import (
    AutomationNodeDoesNotExist,
    AutomationNodeRunLimitExceeded,
)
from jadawel.contrib.automation.nodes.goto import get_goto_destination
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.nodes.node_types import (
    AutomationNodeActionNodeType,
    AutomationNodeType,
)
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.nodes.signals import automation_node_updated
from jadawel.contrib.automation.nodes.tasks import (
    dispatch_node_celery_task,
    resume_waiting_node_celery_task,
)
from jadawel.contrib.automation.nodes.types import (
    AutomationNodeDict,
    NodeDispatchDropped,
    NodeDispatchRetry,
    NodeResumeDropped,
    NodeResumeLater,
)
from jadawel.contrib.automation.workflows.chain import chain_depth
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.exceptions import (
    AutomationWorkflowDoesNotExist,
)
from jadawel.contrib.automation.workflows.signals import (
    automation_workflow_dispatch_updated,
)
from jadawel.core.cache import local_cache
from jadawel.core.db import specific_iterator
from jadawel.core.formula import resolve_formula
from jadawel.core.formula.registries import formula_runtime_function_registry
from jadawel.core.formula.types import JadawelFormulaObject
from jadawel.core.formula.validator import ensure_boolean
from jadawel.core.registries import ImportExportConfig
from jadawel.core.services.exceptions import (
    RuntimeDispatchException,
    ServiceImproperlyConfiguredDispatchException,
    UnexpectedDispatchException,
)
from jadawel.core.services.handler import ServiceHandler
from jadawel.core.services.models import Service
from jadawel.core.services.types import DispatchResult, PendingDispatch
from jadawel.core.storage import ExportZipFile
from jadawel.core.telemetry.utils import jadawel_trace_methods
from jadawel.core.utils import ChildProgressBuilder, MirrorDict, extract_allowed

tracer = trace.get_tracer(__name__)


class AutomationNodeHandler(metaclass=jadawel_trace_methods(tracer)):
    allowed_fields = [
        "label",
        "service",
    ]
    allowed_update_fields = [
        "label",
        "service",
    ]

    def _get_node_cache_key(self, workflow, specific):
        return f"wa_get_{workflow.id}_nodes_{specific}"

    def get_nodes(
        self,
        workflow: AutomationWorkflow,
        specific: Optional[bool] = True,
        base_queryset: Optional[QuerySet] = None,
        with_cache: bool = True,
    ) -> Union[QuerySet[AutomationNode], Iterable[AutomationNode]]:
        """
        Returns all the nodes, filtered by a workflow.

        :param workflow: The workflow associated with the nodes.
        :param specific: A boolean flag indicating whether to return the specific
            nodes and their services
        :param base_queryset: Optional base queryset to filter the results.
        :param with_cache: Whether to return a cached value, if available.
        :return: A queryset or list of automation nodes.
        """

        def _get_nodes(base_queryset=base_queryset):
            if base_queryset is None:
                base_queryset = AutomationNode.objects.all()

            nodes = base_queryset.select_related(
                "workflow__automation__workspace"
            ).filter(workflow=workflow)

            if specific:
                nodes = specific_iterator(nodes.select_related("content_type"))
                service_ids = [
                    node.service_id for node in nodes if node.service_id is not None
                ]
                specific_services_map = {
                    s.id: s
                    for s in ServiceHandler().get_services(
                        base_queryset=Service.objects.filter(id__in=service_ids)
                    )
                }
                for node in nodes:
                    service_id = node.service_id
                    if service_id is not None and service_id in specific_services_map:
                        node.service = specific_services_map[service_id]
            return nodes

        if with_cache and not base_queryset:
            return local_cache.get(
                self._get_node_cache_key(workflow, specific),
                _get_nodes,
            )
        return _get_nodes()

    def invalidate_node_cache(self, workflow):
        """
        Invalidates the node cache. To be used when we add or remove a node from the
        graph.

        :param workflow: The target workflow cache.
        """

        local_cache.delete(self._get_node_cache_key(workflow, True))
        local_cache.delete(self._get_node_cache_key(workflow, False))

    def get_children(self, node: AutomationNode) -> List[AutomationNode]:
        """
        Returns the direct children of the given node.

        :param node: The parent node.
        :return: A list of node instances that are the children of the given node.
        """

        return node.workflow.get_graph().get_children(node)

    def get_node(
        self, node_id: int, base_queryset: Optional[QuerySet] = None
    ) -> AutomationNode:
        """
        Return an AutomationNode by its ID.

        :param node_id: The ID of the AutomationNode.
        :param base_queryset: Can be provided to already filter or apply performance
            improvements to the queryset when it's being executed.
        :raises AutomationNodeDoesNotExist: If the node doesn't exist.
        :return: The model instance of the AutomationNode
        """

        if base_queryset is None:
            base_queryset = AutomationNode.objects.all()

        try:
            return (
                base_queryset.select_related("workflow__automation__workspace")
                .get(id=node_id)
                .specific
            )
        except AutomationNode.DoesNotExist:
            raise AutomationNodeDoesNotExist(node_id)

    def create_node(
        self,
        node_type: AutomationNodeType,
        workflow: AutomationWorkflow,
        **kwargs,
    ) -> AutomationNode:
        """
        Create a new automation node.

        :param node_type: The automation node's type.
        :param workflow: The workflow the automation node is associated with.
        :return: The newly created automation node instance.
        """

        allowed_prepared_values = extract_allowed(
            kwargs, self.allowed_fields + node_type.allowed_fields
        )

        node = node_type.model_class.objects.create(
            workflow=workflow, **allowed_prepared_values
        )

        self.invalidate_node_cache(workflow)

        return node

    def update_node(self, node: AutomationNode, **kwargs) -> AutomationNode:
        """
        Updates fields of the provided AutomationNode.

        :param node: The AutomationNode that should be updated.
        :param kwargs: The fields that should be updated with their
            corresponding values.
        :return: The updated AutomationNode.
        """

        allowed_values = extract_allowed(
            kwargs, self.allowed_update_fields + node.get_type().error_policy_fields
        )

        for key, value in allowed_values.items():
            setattr(node, key, value)

        node.save()

        return node

    def duplicate_node(self, source_node: AutomationNode) -> AutomationNode:
        """
        Duplicates an existing AutomationNode instance.

        :param source_node: The AutomationNode that is being duplicated.
        :raises ValueError: When the provided node is not an instance of
            AutomationNode.
        :return: The duplicated node.
        """

        exported_node = self.export_node(source_node)

        id_mapping = defaultdict(lambda: MirrorDict())
        id_mapping["automation_workflow_nodes"] = MirrorDict()
        id_mapping["integrations"] = MirrorDict()
        id_mapping["services"] = MirrorDict()

        import_export_config = ImportExportConfig(
            include_permission_data=True,
            reduce_disk_space_usage=False,
            is_duplicate=True,
            exclude_sensitive_data=False,
        )

        duplicated_node = self.import_node(
            source_node.workflow,
            exported_node,
            id_mapping=id_mapping,
            import_export_config=import_export_config,
        )

        self.invalidate_node_cache(duplicated_node.workflow)

        return duplicated_node

    def export_node(
        self,
        node: AutomationNode,
        files_zip: Optional[ExportZipFile] = None,
        storage: Optional[Storage] = None,
        cache: Optional[Dict] = None,
        import_export_config: Optional[ImportExportConfig] = None,
    ) -> AutomationNodeDict:
        """
        Serializes the given node.

        :param node: The AutomationNode instance to serialize.
        :param files_zip: A zip file to store files in necessary.
        :param storage: Storage to use.
        :param cache: A cache dictionary to store intermediate results.
        :param import_export_config: Whether sensitive data must be left out.
        :return: The serialized version.
        """

        return node.get_type().export_serialized(
            node,
            import_export_config=import_export_config,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )

    def import_node(
        self,
        workflow: AutomationWorkflow,
        serialized_node: AutomationNodeDict,
        id_mapping: Dict[str, Dict[int, int]],
        *args,
        **kwargs,
    ) -> AutomationNode:
        """
        Creates an instance of AutomationNode using the serialized version
        previously exported with '.export_node'.

        :param workflow: The workflow instance the new node should
            belong to.
        :param serialized_node: The serialized version of the
            AutomationNode.
        :param id_mapping: A map of old->new id per data type
            when we have foreign keys that need to be migrated.
        :return: the newly created instance.
        """

        return self.import_nodes(
            workflow,
            [serialized_node],
            id_mapping,
            *args,
            **kwargs,
        )[0]

    def import_nodes(
        self,
        workflow: AutomationWorkflow,
        serialized_nodes: List[AutomationNodeDict],
        id_mapping: Dict[str, Dict[int, int]],
        cache: Optional[Dict] = None,
        progress: Optional[ChildProgressBuilder] = None,
        *args,
        **kwargs,
    ):
        """
        Import multiple nodes at once.

        :param workflow: The workflow instance the new node should
            belong to.
        :param serialized_nodes: The serialized version of the nodes.
        :param id_mapping: A map of old->new id per data type
            when we have foreign keys that need to be migrated.
        :param cache: A cache dictionary to store intermediate results.
        :return: the newly created instances.
        """

        if cache is None:
            cache = {}

        imported_nodes = []
        for serialized_node in serialized_nodes:
            node_instance = self.import_node_only(
                workflow,
                serialized_node,
                id_mapping,
                cache=cache,
                *args,
                **kwargs,
            )
            imported_nodes.append(node_instance)

            if progress:
                progress.increment(state=IMPORT_SERIALIZED_IMPORTING)

        # We migrate service formulas here to make sure all nodes are imported before
        # we migrate them
        for imported_node in imported_nodes:
            service = imported_node.service.specific
            updated_models = service.get_type().import_formulas(
                service, id_mapping, import_formula, **kwargs
            )

            [u.save() for u in updated_models]

            # The formulas of the node itself, which can read its own result.
            updated_nodes = imported_node.get_type().import_formulas(
                imported_node,
                id_mapping,
                import_formula,
                current_node=imported_node,
                **kwargs,
            )

            [n.save() for n in updated_nodes]

            imported_node.get_type().after_import(imported_node, id_mapping)

        from jadawel.contrib.automation.workflows.start import import_started_workflows

        import_started_workflows(
            workflow, id_mapping, kwargs.get("import_export_config")
        )

        return imported_nodes

    def import_node_only(
        self,
        workflow: AutomationWorkflow,
        serialized_node: AutomationNodeDict,
        id_mapping: Dict[str, Dict[int, int]],
        import_export_config: Optional[ImportExportConfig] = None,
        *args: Any,
        **kwargs: Any,
    ) -> AutomationNode:
        node_type = automation_node_type_registry.get(serialized_node["type"])

        node_instance = node_type.import_serialized(
            workflow,
            serialized_node,
            id_mapping,
            import_export_config=import_export_config,
            *args,
            **kwargs,
        )

        return node_instance

    def _handle_workflow_error(
        self,
        node_history: AutomationNodeHistory,
        iteration_path: str,
        error: str,
        result: Optional[Dict] = None,
    ) -> None:
        """
        Marks the node and the run as failed.

        :param result: What the node returned, if it's considered as failed because
            of that, so that it can be inspected in the history.
        """

        now = timezone.now()
        for history in (node_history.workflow_history, node_history):
            for name, value in message_fields(error).items():
                setattr(history, name, value)
        node_history.workflow_history.completed_on = now
        node_history.workflow_history.status = HistoryStatusChoices.ERROR
        # Only these fields, to keep a cancellation that was requested meanwhile.
        node_history.workflow_history.save(
            update_fields=["completed_on", "message", "message_details", "status"]
        )
        if node_history.workflow_history.simulate_until_node_id is None:
            AutomationHistoryHandler().ensure_default_response(
                node_history.workflow_history
            )

        node_history.completed_on = now
        node_history.status = HistoryStatusChoices.ERROR
        node_history.save()

        AutomationHistoryHandler().create_node_result(
            node_history=node_history,
            result=result,
            iteration_path=iteration_path,
        )

    def _uses_retries(
        self, node: AutomationNode, workflow_history: AutomationWorkflowHistory
    ) -> bool:
        """
        Whether a failed attempt of the node must be repeated. A simulation never
        does, because it's only there to get the sample data of a node. Test runs do,
        so that they show what the published workflow will do.
        """

        return (
            node.get_type().has_error_policy
            and node.on_failure == AutomationNodeOnFailure.RETRY
            and workflow_history.simulate_until_node_id is None
        )

    def _handle_failed_attempt(
        self,
        node: AutomationNode,
        node_history: AutomationNodeHistory,
        iteration_path: str,
        attempt: int,
        error: str,
        can_retry: bool,
        current_iterations: Optional[Dict[int, int]],
        result: Optional[Dict] = None,
    ) -> NodeDispatchRetry | None:
        """
        Applies the error policy of the node to an attempt that failed.

        :param node: The node that failed.
        :param node_history: The history entry of this attempt.
        :param iteration_path: The iteration the node was dispatched in.
        :param attempt: Which attempt this was, starting at 1.
        :param error: What went wrong.
        :param can_retry: Whether another attempt could succeed.
        :param current_iterations: The iterations the node was dispatched in.
        :param result: What the node returned, if anything.
        :return: The next attempt to schedule, or None if the run failed.
        """

        if (
            can_retry
            and self._uses_retries(node, node_history.workflow_history)
            and attempt <= node.max_retries
        ):
            countdown = AUTOMATION_NODE_RETRY_COUNTDOWNS[
                min(attempt, len(AUTOMATION_NODE_RETRY_COUNTDOWNS)) - 1
            ]
            node_history.completed_on = timezone.now()
            message = run_message(
                "retry_follows",
                "{error} Retry {attempt} of {max} follows in {count} seconds.",
                error=error,
                attempt=attempt,
                max=node.max_retries,
                count=countdown,
            )
            for name, value in message_fields(message).items():
                setattr(node_history, name, value)
            node_history.status = HistoryStatusChoices.RETRIED
            # Only used if the task of the next attempt gets lost.
            node_history.resume_at = timezone.now() + timedelta(seconds=countdown)
            node_history.resume_state = {"current_iterations": current_iterations}
            node_history.save()
            AutomationHistoryHandler().create_node_result(
                node_history=node_history,
                result=result,
                iteration_path=iteration_path,
            )
            automation_workflow_dispatch_updated.send(
                self, workflow_history=node_history.workflow_history
            )
            return NodeDispatchRetry(next_attempt=attempt + 1, countdown=countdown)

        if attempt > 1:
            error = run_message(
                "failed_after_attempts",
                "Failed after {count} attempts. {error}",
                count=attempt,
                error=error,
            )

        self._handle_workflow_error(node_history, iteration_path, error, result=result)
        return None

    def _check_retry_condition(
        self,
        node: AutomationNode,
        dispatch_context: AutomationDispatchContext,
        dispatch_result: DispatchResult,
    ) -> bool:
        """
        Whether the retry condition of the node says that the data it just returned
        counts as a failure.

        :raises ServiceImproperlyConfiguredDispatchException: When the condition
            can't be evaluated.
        """

        if not node.get_type().supports_retry_condition:
            return False

        condition = JadawelFormulaObject.to_formula(node.retry_condition)
        if not condition["formula"].strip():
            return False

        context = dispatch_context.clone()
        context.current_node = node
        context.current_node_result = dispatch_result.data
        try:
            return ensure_boolean(
                resolve_formula(condition, formula_runtime_function_registry, context),
                False,
            )
        except Exception as e:
            raise ServiceImproperlyConfiguredDispatchException(
                run_message(
                    "retry_condition_invalid",
                    "The retry condition is invalid. {error}",
                    error=message_of(e),
                )
            ) from e

    def _handle_simulation_notify(
        self, simulate_until_node: AutomationNode | None, node: AutomationNode
    ) -> bool:
        """
        When the simulated node is the current node, refresh the sample data
        and send a node updated signal so that the frontend receives the
        updated sample data.

        Returns True if a signal was sent, False otherwise.
        """

        if simulate_until_node and simulate_until_node.id == node.id:
            service = node.service.specific
            service.refresh_from_db(fields=["sample_data"])
            automation_node_updated.send(self, user=None, node=node)
            return True

        return False

    def dispatch_node(
        self,
        node_id: int,
        history_id: int,
        current_iterations: Optional[Dict[int, int]] = None,
        attempt: int = 1,
    ) -> Signature | NodeDispatchRetry | NodeDispatchDropped | None:
        """
        Dispatch a single node and return a canvas for the next nodes.

        :param node_id: The node to dispatch.
        :param history_id: The AutomationWorkflowHistory ID from which the
            workflow's event payload and node results are derived.
        :param current_iterations: Used by the Iterator node's children.
        :param attempt: Which attempt of this node this is, starting at 1.
        :return result: A signature is returned if there is a next node to
            dispatch, a NodeDispatchRetry if this attempt failed and the node must be
            dispatched again, a NodeDispatchDropped if another task made this attempt,
            otherwise returns None.
        """

        history_handler = AutomationHistoryHandler()

        try:
            workflow_history = history_handler.get_workflow_history(
                history_id=history_id
            )
        except AutomationWorkflowHistoryDoesNotExist as e:
            logger.error(str(e))
            return None

        if (
            workflow_history.status == HistoryStatusChoices.CANCELLED
            or workflow_history.halted
        ):
            # The run was already finalized, e.g. by an earlier dispatch of
            # this run or by the timeout sweep.
            return None

        if workflow_history.cancellation_requested_on is not None:
            # Doesn't change a run that failed after the request, but that one has to
            # stop as well.
            history_handler.finalize_workflow_history_cancellation(workflow_history)
            return None

        error = (
            "Node with ID {} was not found. The node was likely "
            "deleted before the task was executed."
        )
        try:
            node = self.get_node(node_id)
        except AutomationNodeDoesNotExist:
            logger.warning(error.format(node_id))
            return None

        try:
            simulate_until_node = (
                node.workflow.get_graph().get_node(
                    workflow_history.simulate_until_node_id
                )
                if workflow_history.simulate_until_node_id
                else None
            )
        except AutomationNodeDoesNotExist:
            logger.warning(error.format(workflow_history.simulate_until_node_id))
            return None

        if simulate_until_node:
            allowed_nodes = {
                *simulate_until_node.get_previous_nodes(),
                simulate_until_node,
            }
            if node not in allowed_nodes:
                # Return early as the node is not in the path leading to
                # the simulated node.
                return None

        if error := self._get_exceeded_run_limit(workflow_history):
            history_handler.halt_workflow_history(workflow_history, error)
            return None

        dispatch_context = AutomationDispatchContext(
            node.workflow,
            workflow_history,
            event_payload=workflow_history.event_payload,
            simulate_until_node=workflow_history.simulate_until_node,
            current_iterations=current_iterations,
        )
        iteration_path = dispatch_context.get_iteration_path(node)
        node_type: Type[AutomationNodeActionNodeType] = node.get_type()

        if attempt > 1 and not history_handler.take_retry(
            workflow_history, node, iteration_path, attempt
        ):
            return NodeDispatchDropped()

        node_history = history_handler.create_node_history(
            workflow_history=workflow_history,
            node=node,
            started_on=timezone.now(),
            attempt=attempt,
            iteration_path=iteration_path,
        )

        result_data = None
        try:
            # In English, whatever the default language is, because the texts of errors
            # are stored in English next to their code.
            with (
                chain_depth(workflow_history.chain_depth + 1),
                translation.override("en"),
            ):
                dispatch_result = node_type.dispatch(node, dispatch_context)
            if dispatch_result.pending is not None:
                return self._suspend_node(
                    node_history, dispatch_result.pending, current_iterations
                )
            if self._uses_retries(node, workflow_history):
                result_data = dispatch_result.data
                if self._check_retry_condition(node, dispatch_context, dispatch_result):
                    return self._handle_failed_attempt(
                        node,
                        node_history,
                        iteration_path,
                        attempt,
                        run_message(
                            "retry_condition_met", "The retry condition is met."
                        ),
                        can_retry=True,
                        current_iterations=current_iterations,
                        result=result_data,
                    )
        except AutomationNodeRunLimitExceeded as e:
            self._handle_workflow_error(node_history, iteration_path, message_of(e))
            # The next items of a loop would fail in the same way.
            history_handler.halt_workflow_history(workflow_history, message_of(e))
            return None
        except ServiceImproperlyConfiguredDispatchException as e:
            error = run_message(
                "step_misconfigured",
                "The node {node} is misconfigured and cannot be dispatched. {error}",
                node=node.id,
                error=message_of(e),
            )
            retry = self._handle_failed_attempt(
                node,
                node_history,
                iteration_path,
                attempt,
                error,
                can_retry=isinstance(e, RuntimeDispatchException),
                current_iterations=current_iterations,
                result=result_data,
            )
            self._handle_simulation_notify(simulate_until_node, node)
            return retry
        except UnexpectedDispatchException as e:
            original_workflow = node.workflow.get_original()
            error = run_message(
                "step_failed",
                "Error while running workflow {workflow}. Error: {error}",
                workflow=original_workflow.id,
                error=message_of(e),
            )
            logger.warning(error)
            retry = self._handle_failed_attempt(
                node,
                node_history,
                iteration_path,
                attempt,
                error,
                can_retry=isinstance(e, RuntimeDispatchException),
                current_iterations=current_iterations,
            )
            self._handle_simulation_notify(simulate_until_node, node)
            return retry
        except Exception as e:
            original_workflow = node.workflow.get_original()

            error = run_message(
                "step_failed_unexpectedly",
                "Unexpected error while running workflow {workflow}. Error: {error}",
                workflow=original_workflow.id,
                error=message_of(e),
            )
            logger.exception(error)
            self._handle_workflow_error(node_history, iteration_path, error)
            self._handle_simulation_notify(simulate_until_node, node)
            return None

        # Return early if this is a simulation as we've reached the
        # simulated node.
        if self._handle_simulation_notify(simulate_until_node, node):
            return None

        return self._complete_node_dispatch(
            node,
            node_history,
            dispatch_context,
            dispatch_result,
            current_iterations,
        )

    def _complete_node_dispatch(
        self,
        node: AutomationNode,
        node_history: AutomationNodeHistory,
        dispatch_context: AutomationDispatchContext,
        dispatch_result: DispatchResult,
        current_iterations: Optional[Dict[int, int]],
    ) -> Signature | None:
        """
        Stores the result of a node that succeeded and returns what follows it.

        :return: The canvas of its children and next nodes, or None if it's the last.
        """

        history_id = node_history.workflow_history_id

        AutomationHistoryHandler().create_node_result(
            node_history=node_history,
            result=dispatch_result.data,
            iteration_path=node_history.iteration_path,
        )

        to_chain = []
        if node.get_children():
            node_data = dispatch_result.data["results"]

            # For simulations, we only need the first iteration.
            if dispatch_context.simulate_until_node:
                iterations = [0]
            else:
                iterations = range(len(node_data))

            groups_to_chain = self._get_iterations_canvas(
                node, history_id, dispatch_context.current_iterations, iterations
            )

            if groups_to_chain:
                canvas = chain(*groups_to_chain)
                to_chain.append(canvas)

        now = timezone.now()
        node_history.completed_on = now
        node_history.status = HistoryStatusChoices.SUCCESS
        node_history.save()

        if dispatch_result.destination_service_id is not None:
            next_nodes = [
                get_goto_destination(
                    node.workflow, dispatch_result.destination_service_id
                )
            ]
        else:
            # Handle non-iterator nodes, including iterator children.
            next_nodes = node.get_next_nodes(dispatch_result.output_uid)
        if next_nodes:
            to_chain.append(
                group(
                    [
                        dispatch_node_celery_task.si(
                            n.id, history_id, current_iterations
                        )
                        for n in next_nodes
                    ]
                ),
            )

        if to_chain:
            return chain(*to_chain)
        else:
            # This is the end of this branch
            return None

    def _get_iterations_canvas(
        self,
        node: AutomationNode,
        history_id: int,
        current_iterations: Dict[int, int],
        iterations: Iterable[int],
    ) -> List[Signature]:
        """
        Returns the dispatch of the children of a loop, for each given iteration.

        :param current_iterations: The iterations of the loops around this loop.
        """

        children = node.get_children()
        return [
            group(
                [
                    dispatch_node_celery_task.si(
                        child.id, history_id, {**current_iterations, node.id: index}
                    )
                    for child in children
                ]
            )
            for index in iterations
        ]

    def _get_run_deadline(self, workflow_history: AutomationWorkflowHistory):
        return workflow_history.started_on + timedelta(
            hours=settings.AUTOMATION_WORKFLOW_TIMEOUT_HOURS
        )

    def _get_exceeded_run_limit(
        self, workflow_history: AutomationWorkflowHistory
    ) -> Optional[str]:
        """
        Whether the run may not dispatch another node, checked before each dispatch.

        :return: The error to show in the history, None if no limit is exceeded.
        """

        if timezone.now() >= self._get_run_deadline(workflow_history):
            return run_message(
                "run_too_long",
                "The run was stopped because it took longer than {count} hours.",
                count=settings.AUTOMATION_WORKFLOW_TIMEOUT_HOURS,
            )

        return None

    def _get_resume_countdown(self, resume_at: datetime) -> int:
        """
        Seconds until the task of a waiting node has to come back. Rounded up, so that
        it doesn't come back just too early.
        """

        remaining = math.ceil((resume_at - timezone.now()).total_seconds())
        return max(0, min(remaining, AUTOMATION_WAITING_NODE_MAX_COUNTDOWN_SECONDS))

    def _suspend_node(
        self,
        node_history: AutomationNodeHistory,
        pending: PendingDispatch,
        current_iterations: Optional[Dict[int, int]],
    ) -> Signature | None:
        """
        Stores everything that is needed to go on with a node later, so that no worker
        is held while it waits. The run stays `STARTED`.

        :param node_history: The history entry of the node that has to wait.
        :param pending: What the service of the node returned.
        :param current_iterations: The iterations the node was dispatched in.
        :return: The task that goes on with the node, or None if the run failed.
        """

        workflow_history = node_history.workflow_history
        if pending.resume_at >= self._get_run_deadline(workflow_history):
            error = run_message(
                "wait_past_run_limit",
                "The wait would end after the time limit of the run, which is {count} "
                "hours.",
                count=settings.AUTOMATION_WORKFLOW_TIMEOUT_HOURS,
            )
            self._handle_workflow_error(
                node_history, node_history.iteration_path, error
            )
            # The next items of a loop have even less time left, so they don't start.
            AutomationHistoryHandler().halt_workflow_history(workflow_history, error)
            return None

        node_history.status = HistoryStatusChoices.WAITING
        node_history.resume_at = pending.resume_at
        node_history.resume_state = {
            "state": pending.state,
            "current_iterations": current_iterations,
        }
        node_history.save()

        automation_workflow_dispatch_updated.send(
            self, workflow_history=workflow_history
        )

        return resume_waiting_node_celery_task.si(node_history.id).set(
            countdown=self._get_resume_countdown(pending.resume_at)
        )

    def _get_resume_obstacle(self, workflow: AutomationWorkflow) -> Optional[str]:
        """
        Why a run that waited may not go on. A run goes on with the version of the
        workflow it was started with, so changing or publishing the workflow meanwhile
        is no obstacle.

        :param workflow: The version of the workflow that runs.
        :return: The reason to show in the history, None if there is none.
        """

        from jadawel.contrib.automation.workflows.handler import (
            AutomationWorkflowHandler,
        )

        try:
            original_workflow = workflow.get_original()
        except AutomationWorkflowDoesNotExist:
            return run_message(
                "workflow_deleted",
                "The run was stopped because the workflow was deleted meanwhile.",
            )

        if workflow.is_original() or workflow.state == WorkflowState.TEST_CLONE:
            return None

        published_workflow = AutomationWorkflowHandler().get_published_workflow(
            original_workflow, with_cache=False
        )
        if published_workflow is None or published_workflow.state != WorkflowState.LIVE:
            return run_message(
                "workflow_not_live",
                "The run was stopped because the workflow was paused, disabled or "
                "unpublished meanwhile.",
            )

        return None

    def resume_waiting_node(
        self, node_history_id: int
    ) -> Signature | NodeResumeLater | NodeResumeDropped | None:
        """
        Goes on with a node that was waiting. A task can be delivered more than once and
        `requeue_overdue_nodes` makes extra ones, so the node is taken with a
        conditional update: only one task goes on with it.

        :param node_history_id: The history entry of the node.
        :return: The canvas of what follows the node, None if nothing does,
            `NodeResumeLater` if it isn't time yet, or `NodeResumeDropped` if this task
            has nothing to do.
        """

        history_handler = AutomationHistoryHandler()

        node_history = (
            AutomationNodeHistory.objects.select_related(
                "workflow_history__workflow__automation__workspace",
                "workflow_history__cancellation_requested_by",
            )
            .filter(id=node_history_id, status=HistoryStatusChoices.WAITING)
            .first()
        )
        if node_history is None:
            # Another task took it, or the workflow was deleted with its history.
            return NodeResumeDropped()

        workflow_history = node_history.workflow_history
        if (
            workflow_history.status == HistoryStatusChoices.CANCELLED
            or workflow_history.halted
        ):
            history_handler.close_waiting_nodes(
                workflow_history,
                workflow_history.status,
                stored_message(workflow_history),
            )
            return NodeResumeDropped()

        if workflow_history.cancellation_requested_on is not None:
            if history_handler.cancel_waiting_workflow_history(workflow_history):
                # The rest of the chain does nothing but closing the run.
                return None
            return NodeResumeDropped()

        error = self._get_resume_obstacle(workflow_history.workflow)
        if error is None and node_history.resume_at > timezone.now():
            return NodeResumeLater(
                countdown=self._get_resume_countdown(node_history.resume_at)
            )

        # The limits don't have to be checked: the run was refused to wait for longer
        # than it may take, and they are checked again for the next node.
        taken = AutomationNodeHistory.objects.filter(
            id=node_history.id, status=HistoryStatusChoices.WAITING
        ).update(status=HistoryStatusChoices.STARTED)
        if not taken:
            return NodeResumeDropped()

        resume_state = node_history.resume_state
        node_history.resume_state = None

        if error is not None:
            node_history.status = HistoryStatusChoices.CANCELLED
            for name, value in message_fields(error).items():
                setattr(node_history, name, value)
            node_history.completed_on = timezone.now()
            node_history.save()
            history_handler.halt_workflow_history(
                workflow_history, error, status=HistoryStatusChoices.CANCELLED
            )
            return None

        node = self.get_node(node_history.node_id)
        current_iterations = resume_state["current_iterations"]
        dispatch_context = AutomationDispatchContext(
            node.workflow,
            workflow_history,
            event_payload=workflow_history.event_payload,
            current_iterations=current_iterations,
        )

        try:
            dispatch_result = node.get_type().resume_dispatch(
                node, resume_state["state"], dispatch_context
            )
        except Exception as e:
            error = run_message(
                "resume_failed",
                "Unexpected error while going on after a wait. Error: {error}",
                error=message_of(e),
            )
            logger.exception(error)
            self._handle_workflow_error(
                node_history, node_history.iteration_path, error
            )
            return None

        canvas = self._complete_node_dispatch(
            node, node_history, dispatch_context, dispatch_result, current_iterations
        )
        automation_workflow_dispatch_updated.send(
            self, workflow_history=workflow_history
        )
        return canvas

    @transaction.atomic
    def requeue_overdue_nodes(self) -> int:
        """
        Makes a new task for the nodes that wait, or that have to be tried again, whose
        task never came back, e.g. because the broker was restarted without its data.
        The rest of the run was in that task too, so it's computed again from the graph.

        :return: The number of nodes that got a new task.
        """

        now = timezone.now()
        requeue_before = now - timedelta(
            seconds=AUTOMATION_WAITING_NODE_REQUEUE_INTERVAL_SECONDS
        )

        waiting = Q(
            status=HistoryStatusChoices.WAITING,
            resume_at__lt=now
            - timedelta(seconds=AUTOMATION_WAITING_NODE_OVERDUE_SECONDS),
        )
        # A run that ended has no retries anymore.
        retried = Q(
            status=HistoryStatusChoices.RETRIED,
            resume_at__lt=now
            - timedelta(seconds=AUTOMATION_RETRIED_NODE_OVERDUE_SECONDS),
            workflow_history__halted=False,
        ) & ~Q(workflow_history__status=HistoryStatusChoices.CANCELLED)

        # A locked one isn't lost: a task is going on with it right now.
        overdue = (
            AutomationNodeHistory.objects.filter(
                waiting | retried, resume_state__isnull=False
            )
            .select_related("workflow_history")
            .select_for_update(of=("self",), skip_locked=True)
        )

        count = 0
        for node_history in overdue:
            requeued_at = node_history.resume_state.get("requeued_at")
            if requeued_at and parse_datetime(requeued_at) > requeue_before:
                continue

            workflow_history = node_history.workflow_history
            current_iterations = node_history.resume_state["current_iterations"]
            try:
                rest = self._get_rest_of_run(
                    self.get_node(node_history.node_id),
                    workflow_history,
                    current_iterations,
                )
            except Exception as e:
                logger.exception(f"The node history {node_history.id} can't go on: {e}")
                error = run_message(
                    "interrupted", "The run was interrupted and can't go on."
                )
                AutomationHistoryHandler().close_waiting_nodes(
                    workflow_history, HistoryStatusChoices.ERROR, error
                )
                AutomationHistoryHandler().halt_workflow_history(
                    workflow_history, error
                )
                continue

            node_history.resume_state["requeued_at"] = now.isoformat()
            node_history.save(update_fields=["resume_state"])

            logger.warning(
                f"The node history {node_history.id} is overdue, its task is scheduled "
                "again."
            )
            if node_history.status == HistoryStatusChoices.WAITING:
                task = resume_waiting_node_celery_task.si(node_history.id)
            else:
                task = dispatch_node_celery_task.si(
                    node_history.node_id,
                    workflow_history.id,
                    current_iterations,
                    attempt=node_history.attempt + 1,
                )
            canvas = chain(task, *rest)
            transaction.on_commit(canvas.delay)
            count += 1

        return count

    def _get_rest_of_run(
        self,
        node: AutomationNode,
        workflow_history: AutomationWorkflowHistory,
        current_iterations: Optional[Dict[int, int]],
    ) -> List[Signature]:
        """
        Returns what the run has to do after the given node and the nodes that follow it
        directly: the next iterations of the loop it's in, what follows that loop, the
        same for the loops around it, and closing the run.
        """

        from jadawel.contrib.automation.workflows.tasks import (
            handle_workflow_dispatch_done,
        )

        # The keys are strings after they were stored as JSON.
        iterations = {int(k): v for k, v in (current_iterations or {}).items()}
        parents = node.get_parent_nodes()
        rest = []

        for depth in range(len(parents) - 1, -1, -1):
            parent = parents[depth]
            outer = {p.id: iterations[p.id] for p in parents[:depth]}
            result = AutomationHistoryHandler().get_node_result(
                workflow_history,
                parent,
                ".".join(str(iterations[p.id]) for p in parents[:depth]),
            )
            rest += self._get_iterations_canvas(
                parent,
                workflow_history.id,
                outer,
                range(iterations[parent.id] + 1, len(result["results"])),
            )
            if next_nodes := parent.get_next_nodes():
                rest.append(
                    group(
                        [
                            dispatch_node_celery_task.si(
                                n.id, workflow_history.id, outer
                            )
                            for n in next_nodes
                        ]
                    )
                )

        rest.append(handle_workflow_dispatch_done.si(history_id=workflow_history.id))
        return rest
