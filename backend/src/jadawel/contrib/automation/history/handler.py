import time
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Union

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import IntegrityError, transaction
from django.db.models import (
    Count,
    Exists,
    F,
    Func,
    IntegerField,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Subquery,
    Window,
    prefetch_related_objects,
)
from django.db.models.fields.json import KeyTransform
from django.db.models.functions import Coalesce, RowNumber
from django.utils import timezone

from arabase.run_messages import message_fields, run_message
from jadawel.contrib.automation.history.constants import HistoryStatusChoices
from jadawel.contrib.automation.history.exceptions import (
    AutomationNodeHistoryDoesNotExist,
    AutomationWorkflowHistoryCancellationAlreadyRequested,
    AutomationWorkflowHistoryDoesNotExist,
    AutomationWorkflowHistoryNodeResultDoesNotExist,
    AutomationWorkflowHistoryNotRunning,
)
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationNodeResult,
    AutomationWorkflowHistory,
    AutomationWorkflowHistoryResponse,
)
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.contrib.integrations.core.constants import RESPONSE_BODY_TYPE


class AutomationHistoryHandler:
    RESPONSE_POLL_INITIAL_INTERVAL_SECONDS = 0.1
    RESPONSE_POLL_MAX_INTERVAL_SECONDS = 1.0
    RESPONSE_POLL_BACKOFF_MULTIPLIER = 2

    # What the page of a run shows of a result before it's opened: the branch that was
    # taken, and whether the run went back to an earlier step.
    RESULT_SUMMARY = ("edge", "went_back")

    # How many steps of each run, and how many bytes of their results together, are in
    # the list of runs for a client that doesn't ask for them separately.
    MAX_LISTED_NODE_HISTORIES = 100
    MAX_LISTED_RESULTS_SIZE = 1024 * 1024

    def get_workflow_histories(
        self, workflow: AutomationWorkflow, base_queryset: Optional[QuerySet] = None
    ) -> QuerySet[AutomationWorkflowHistory]:
        """
        Returns all the AutomationWorkflowHistory related to the provided workflow.
        Their steps aren't loaded, see `load_node_histories`.

        Excludes any simulation histories that haven't yet been deleted.
        """

        if base_queryset is None:
            base_queryset = AutomationWorkflowHistory.objects.all()

        return base_queryset.filter(
            original_workflow=workflow,
            simulate_until_node__isnull=True,
        )

    def annotate_node_histories(
        self, workflow_histories: QuerySet[AutomationWorkflowHistory]
    ) -> QuerySet[AutomationWorkflowHistory]:
        """
        Adds what is shown of the steps of a run before it's opened: how many there are,
        and whether one is waiting.
        """

        node_histories = AutomationNodeHistory.objects.filter(
            workflow_history=OuterRef("id")
        )
        return workflow_histories.annotate(
            node_history_count=Coalesce(
                Subquery(
                    node_histories.order_by()
                    .values("workflow_history")
                    .annotate(count=Count("id"))
                    .values("count")
                ),
                0,
            ),
            is_waiting=Exists(
                node_histories.filter(status=HistoryStatusChoices.WAITING)
            ),
        )

    def get_node_histories(
        self, base_queryset: Optional[QuerySet] = None
    ) -> QuerySet[AutomationNodeHistory]:
        """
        Returns the steps of runs in the order they started. Their results aren't loaded,
        because each can be large, see `summarize_results`.
        """

        if base_queryset is None:
            base_queryset = AutomationNodeHistory.objects.all()

        results = (
            AutomationNodeResult.objects.defer("result")
            .annotate(
                **{key: KeyTransform(key, "result") for key in self.RESULT_SUMMARY},
                # Of the compressed value, but known without reading that.
                size=Func(
                    "result", function="pg_column_size", output_field=IntegerField()
                ),
            )
            .order_by("id")
        )
        return (
            base_queryset.select_related("node", "node__workflow")
            .prefetch_related(Prefetch("node_results", queryset=results))
            .order_by("started_on", "id")
        )

    def summarize_results(self, node_histories: Iterable[AutomationNodeHistory]):
        """
        Gives the results of these steps, which `get_node_histories` returned, only the
        keys that are shown without opening them.
        """

        for node_history in node_histories:
            for node_result in node_history.node_results.all():
                node_result.result = {
                    key: value
                    for key in self.RESULT_SUMMARY
                    if (value := getattr(node_result, key)) is not None
                }

    def load_node_histories(
        self, workflow_histories: List[AutomationWorkflowHistory]
    ) -> None:
        """
        Loads the steps of these runs with their results, for a client that expects them
        in the run itself. Neither a run with very many steps nor large results may fill
        the memory, so only the first steps are loaded, and results as long as there is
        room for them.
        """

        prefetch_related_objects(
            workflow_histories,
            Prefetch(
                "node_histories",
                queryset=self.get_node_histories()
                .annotate(
                    number=Window(
                        RowNumber(),
                        partition_by="workflow_history",
                        order_by=["started_on", "id"],
                    )
                )
                .filter(number__lte=self.MAX_LISTED_NODE_HISTORIES),
            ),
        )
        node_histories = [
            node_history
            for workflow_history in workflow_histories
            for node_history in workflow_history.node_histories.all()
        ]
        self.summarize_results(node_histories)

        room, loaded = self.MAX_LISTED_RESULTS_SIZE, {}
        for node_history in node_histories:
            for node_result in node_history.node_results.all():
                if node_result.size <= room:
                    room -= node_result.size
                    loaded[node_result.id] = node_result
                else:
                    node_result.result["_omitted"] = (
                        "This result is too large to be listed with the run. Reload the "
                        "page to see it."
                    )
        for result_id, result in AutomationNodeResult.objects.filter(
            id__in=loaded
        ).values_list("id", "result"):
            loaded[result_id].result = result

    def get_node_history(
        self, node_history_id: int, base_queryset: Optional[QuerySet] = None
    ) -> AutomationNodeHistory:
        """
        :raises AutomationNodeHistoryDoesNotExist: If the step of a run doesn't exist.
        """

        if base_queryset is None:
            base_queryset = AutomationNodeHistory.objects.all()

        try:
            return base_queryset.select_related("workflow_history").get(
                id=node_history_id
            )
        except AutomationNodeHistory.DoesNotExist:
            raise AutomationNodeHistoryDoesNotExist(node_history_id)

    def get_workflow_history(
        self, history_id: int, base_queryset: Optional[QuerySet] = None
    ) -> AutomationWorkflowHistory:
        """
        Returns a AutomationWorkflowHistory by its ID.

        :param history_id: The ID of the AutomationWorkflowHistory.
        :param base_queryset: Can be provided to already filter or apply performance
            improvements to the queryset when it's being executed.
        :raises AutomationWorkflowHistoryDoesNotExist: If the history doesn't exist.
        :return: The model instance of the AutomationWorkflowHistory
        """

        if base_queryset is None:
            base_queryset = AutomationWorkflowHistory.objects.all()

        try:
            return base_queryset.select_related(
                "workflow__automation__workspace", "cancellation_requested_by"
            ).get(id=history_id)
        except AutomationWorkflowHistory.DoesNotExist:
            raise AutomationWorkflowHistoryDoesNotExist(history_id)

    def create_workflow_history(
        self,
        original_workflow: AutomationWorkflow,
        workflow: AutomationWorkflow,
        started_on: datetime,
        is_test_run: bool,
        event_payload: Optional[Union[Dict, List[Dict]]] = None,
        simulate_until_node: Optional[AutomationNode] = None,
        status: HistoryStatusChoices = HistoryStatusChoices.STARTED,
        completed_on: Optional[datetime] = None,
        message: str = "",
        chain_depth: int = 0,
    ) -> AutomationWorkflowHistory:
        """Creates a history entry for a Workflow run."""

        return AutomationWorkflowHistory.objects.create(
            workflow=workflow,
            original_workflow=original_workflow,
            started_on=started_on,
            is_test_run=is_test_run,
            simulate_until_node=simulate_until_node,
            event_payload=event_payload,
            status=status,
            completed_on=completed_on,
            **message_fields(message),
            chain_depth=chain_depth,
        )

    def request_workflow_history_cancellation(
        self, workflow_history: AutomationWorkflowHistory, user: AbstractUser
    ) -> AutomationWorkflowHistory:
        """
        Records that `user` asked for the given run to be cancelled.

        This is the first phase of a cooperative cancellation: nothing is stopped
        here. The runner reads the request fields before dispatching every node and
        finalizes the run itself, see `finalize_workflow_history_cancellation`.

        The update is conditional so that it never clobbers a run that has just
        reached a terminal status, and so that only the first request is recorded:
        a later one is refused and keeps the attribution of the first requester,
        which tells that later requester somebody else asked before them.

        :param workflow_history: The run to cancel.
        :param user: The user requesting the cancellation.
        :raises AutomationWorkflowHistoryNotRunning: If the run already resolved.
        :raises AutomationWorkflowHistoryCancellationAlreadyRequested: If the
            cancellation of the run was already requested.
        :return: The refreshed workflow history.
        """

        waiting_nodes = AutomationNodeHistory.objects.filter(
            workflow_history_id=workflow_history.id,
            status=HistoryStatusChoices.WAITING,
        )

        # A run that failed goes on with the next iterations of a loop, so it can still
        # be waiting.
        updated = AutomationWorkflowHistory.objects.filter(
            Q(status=HistoryStatusChoices.STARTED) | Exists(waiting_nodes),
            id=workflow_history.id,
            cancellation_requested_on__isnull=True,
        ).update(
            cancellation_requested_by=user,
            cancellation_requested_on=timezone.now(),
        )

        # Whether we won the update or not, the row decides the outcome: a run that
        # already resolved is an error even if our request landed first. A run that
        # is still running but wasn't updated was already flagged by someone else.
        workflow_history = self.get_workflow_history(workflow_history.id)
        if (
            workflow_history.status != HistoryStatusChoices.STARTED
            and not waiting_nodes.exists()
        ):
            raise AutomationWorkflowHistoryNotRunning(workflow_history.id)
        if not updated:
            raise AutomationWorkflowHistoryCancellationAlreadyRequested(
                workflow_history.id
            )

        return workflow_history

    def finalize_workflow_history_cancellation(
        self, workflow_history: AutomationWorkflowHistory
    ) -> bool:
        """
        Marks a run whose cancellation was requested as `CANCELLED`.

        Called by the runner when it notices the cancellation request before
        dispatching a node. The update is guarded on the run still being `STARTED`
        so that it is idempotent: it never overwrites a run that was resolved in
        the meantime (e.g. by the timeout sweep or the dispatch-done handler), and
        it stays safe if dispatches within a run ever execute concurrently. In any case
        none of its nodes is dispatched anymore.

        :param workflow_history: The run to finalize.
        :return: True if this call performed the finalization.
        """

        # requester can be None if the user's account was deleted.
        requester = workflow_history.cancellation_requested_by
        if requester is not None:
            message = run_message(
                "cancelled_by",
                "Cancelled by {name} ({id}).",
                name=requester.first_name,
                id=requester.id,
            )
        else:
            message = run_message("cancelled", "Cancelled.")

        AutomationWorkflowHistory.objects.filter(id=workflow_history.id).update(
            halted=True
        )
        updated = AutomationWorkflowHistory.objects.filter(
            id=workflow_history.id,
            status=HistoryStatusChoices.STARTED,
        ).update(
            status=HistoryStatusChoices.CANCELLED,
            completed_on=timezone.now(),
            **message_fields(message),
        )
        return updated == 1

    def count_jump(self, workflow_history: AutomationWorkflowHistory) -> bool:
        """
        Counts that a run goes back to an earlier step.

        :return: Whether it may, False if it did that too often already.
        """

        return bool(
            AutomationWorkflowHistory.objects.filter(
                id=workflow_history.id,
                jump_count__lt=settings.AUTOMATION_MAX_JUMPS_PER_RUN,
            ).update(jump_count=F("jump_count") + 1)
        )

    def halt_workflow_history(
        self,
        workflow_history: AutomationWorkflowHistory,
        message: str,
        status: HistoryStatusChoices = HistoryStatusChoices.ERROR,
    ) -> None:
        """
        Ends a run for good: none of its nodes is dispatched anymore, not even those of
        the next iterations of a loop. A run that already failed keeps its error.
        """

        histories = AutomationWorkflowHistory.objects.filter(id=workflow_history.id)
        histories.update(halted=True)
        histories.filter(status=HistoryStatusChoices.STARTED).update(
            status=status, completed_on=timezone.now(), **message_fields(message)
        )

    def close_waiting_nodes(
        self,
        workflow_history: AutomationWorkflowHistory,
        status: HistoryStatusChoices,
        message: str,
    ) -> int:
        """
        Ends the nodes of a run that are waiting, because the run itself ended.

        :return: How many nodes were waiting.
        """

        return AutomationNodeHistory.objects.filter(
            workflow_history=workflow_history, status=HistoryStatusChoices.WAITING
        ).update(
            status=status,
            completed_on=timezone.now(),
            resume_state=None,
            **message_fields(message),
        )

    def take_retry(
        self,
        workflow_history: AutomationWorkflowHistory,
        node: AutomationNode,
        iteration_path: str,
        attempt: int,
    ) -> bool:
        """
        Takes the next attempt of a node that failed. There can be more than one task
        for it, as a lost one is made again and may only have been late. The task that
        gets here first makes the attempt.

        :param attempt: The attempt that is about to be made.
        :return: Whether the caller may make it.
        """

        return bool(
            AutomationNodeHistory.objects.filter(
                workflow_history=workflow_history,
                node=node,
                iteration_path=iteration_path,
                attempt=attempt - 1,
                status=HistoryStatusChoices.RETRIED,
                resume_state__isnull=False,
            ).update(resume_state=None)
        )

    def cancel_waiting_workflow_history(
        self, workflow_history: AutomationWorkflowHistory
    ) -> bool:
        """
        Ends a run whose cancellation was requested right away if it's waiting, as
        nothing else would notice the request before the wait is over. A run that
        already failed keeps its error, but its other iterations don't run anymore.

        :return: Whether the run was waiting.
        """

        if not self.close_waiting_nodes(
            workflow_history, HistoryStatusChoices.CANCELLED, ""
        ):
            return False

        self.finalize_workflow_history_cancellation(workflow_history)
        return True

    def create_node_history(
        self,
        workflow_history: AutomationWorkflowHistory,
        node: AutomationNode,
        started_on: datetime,
        status: HistoryStatusChoices = HistoryStatusChoices.STARTED,
        completed_on: Optional[datetime] = None,
        message: str = "",
        attempt: int = 1,
        iteration_path: str = "",
    ) -> AutomationNodeHistory:
        """Creates a history entry for a Node dispatch."""

        return AutomationNodeHistory.objects.create(
            workflow_history=workflow_history,
            node=node,
            started_on=started_on,
            status=status,
            completed_on=completed_on,
            **message_fields(message),
            attempt=attempt,
            iteration_path=iteration_path,
        )

    def create_node_result(
        self,
        node_history: AutomationNodeHistory,
        result: Optional[Union[Dict, List[Dict]]] = None,
        iteration_path: str = "",
    ) -> AutomationNodeResult:
        """Saves the result of a Node dispatch."""

        result = result if result else {}
        return AutomationNodeResult.objects.create(
            node_history=node_history,
            iteration_path=iteration_path,
            result=result,
        )

    def get_node_result(self, history, node, iteration_path):
        """
        Returns the result for the given history/node/iteration_path. A node that
        was dispatched more than once has a result for each time; the last one counts.
        """

        node_result = (
            AutomationNodeResult.objects.only("result")
            .filter(
                node_history__workflow_history_id=history.id,
                node_history__node_id=node.id,
                iteration_path=iteration_path,
            )
            .order_by("-id")
            .first()
        )
        if node_result is None:
            raise AutomationWorkflowHistoryNodeResultDoesNotExist()

        return node_result.result

    def create_workflow_history_response(
        self,
        workflow_history: AutomationWorkflowHistory,
        status_code: int,
        headers: Optional[Dict[str, str]] = None,
        body=None,
        body_type: str = RESPONSE_BODY_TYPE.EMPTY,
        source_node: Optional[AutomationNode] = None,
        is_default: bool = False,
    ) -> tuple[AutomationWorkflowHistoryResponse, bool]:
        """
        Creates the workflow response if one doesn't already exist.
        """

        try:
            with transaction.atomic():
                return (
                    AutomationWorkflowHistoryResponse.objects.create(
                        workflow_history=workflow_history,
                        status_code=status_code,
                        headers=headers or {},
                        body=body,
                        body_type=body_type,
                        source_node=source_node,
                        is_default=is_default,
                    ),
                    True,
                )
        except IntegrityError:
            return (
                AutomationWorkflowHistoryResponse.objects.get(
                    workflow_history=workflow_history
                ),
                False,
            )

    def ensure_default_response(
        self, workflow_history: AutomationWorkflowHistory
    ) -> AutomationWorkflowHistoryResponse:
        """
        Ensures the workflow history has a default empty 204 response.
        """

        response, _ = self.create_workflow_history_response(
            workflow_history,
            status_code=204,
            headers={},
            body=None,
            body_type=RESPONSE_BODY_TYPE.EMPTY,
            is_default=True,
        )
        return response

    def get_workflow_history_response(
        self, workflow_history: AutomationWorkflowHistory
    ) -> Optional[AutomationWorkflowHistoryResponse]:
        try:
            return AutomationWorkflowHistoryResponse.objects.get(
                workflow_history=workflow_history
            )
        except AutomationWorkflowHistoryResponse.DoesNotExist:
            return None

    def wait_for_workflow_response(
        self,
        workflow_history: AutomationWorkflowHistory,
        timeout_seconds: int,
    ) -> Optional[AutomationWorkflowHistoryResponse]:
        """
        Polls with bounded backoff until a response exists or the timeout expires.
        """

        deadline = time.monotonic() + timeout_seconds
        poll_interval = self.RESPONSE_POLL_INITIAL_INTERVAL_SECONDS
        while time.monotonic() < deadline:
            workflow_history.refresh_from_db(fields=["status", "completed_on"])
            if response := self.get_workflow_history_response(workflow_history):
                return response

            if workflow_history.status != HistoryStatusChoices.STARTED:
                return self.ensure_default_response(workflow_history)

            remaining_seconds = deadline - time.monotonic()
            if remaining_seconds <= 0:
                break

            time.sleep(min(poll_interval, remaining_seconds))
            poll_interval = min(
                poll_interval * self.RESPONSE_POLL_BACKOFF_MULTIPLIER,
                self.RESPONSE_POLL_MAX_INTERVAL_SECONDS,
            )

        return None
