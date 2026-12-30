from typing import Dict, List, Union

from django.contrib.auth.models import AbstractUser
from django.db.models import QuerySet

from jadawel.contrib.automation.history.exceptions import (
    AutomationWorkflowHistoryDoesNotExist,
)
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.workflows.exceptions import (
    AutomationWorkflowDoesNotExist,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.automation.workflows.operations import (
    ReadAutomationWorkflowOperationType,
    UpdateAutomationWorkflowOperationType,
)
from jadawel.contrib.automation.workflows.signals import (
    automation_workflow_dispatch_cancellation_requested,
    automation_workflow_dispatch_done,
)
from jadawel.core.handler import CoreHandler


class AutomationHistoryService:
    def __init__(self):
        self.handler = AutomationHistoryHandler()
        self.workflow_handler = AutomationWorkflowHandler()

    def get_workflow_histories(
        self, user: AbstractUser, workflow_id: int
    ) -> QuerySet[AutomationWorkflowHistory]:
        """
        Returns an AutomationWorkflowHistory queryset related to a workflow.

        :param user: The user requesting the workflow history.
        :param workflow_id: The ID of the workflow.
        :return: A queryset of workflow histories.
        """

        workflow = self.workflow_handler.get_workflow(workflow_id)

        CoreHandler().check_permissions(
            user,
            ReadAutomationWorkflowOperationType.type,
            workspace=workflow.automation.workspace,
            context=workflow,
        )

        return self.handler.get_workflow_histories(workflow)

    def _check_can_read(
        self, user: AbstractUser, workflow_history: AutomationWorkflowHistory
    ) -> None:
        """
        Whoever may read the workflow may read its runs.

        :raises AutomationWorkflowHistoryDoesNotExist: If the run is a simulation run,
            or if its workflow doesn't exist anymore.
        """

        try:
            if workflow_history.simulate_until_node_id is not None:
                raise AutomationWorkflowDoesNotExist()
            workflow = self.workflow_handler.get_workflow(
                workflow_history.original_workflow_id
            )
        except AutomationWorkflowDoesNotExist as e:
            raise AutomationWorkflowHistoryDoesNotExist(workflow_history.id) from e

        CoreHandler().check_permissions(
            user,
            ReadAutomationWorkflowOperationType.type,
            workspace=workflow.automation.workspace,
            context=workflow,
        )

    def get_node_histories(
        self, user: AbstractUser, workflow_history_id: int
    ) -> QuerySet[AutomationNodeHistory]:
        """
        Returns the steps of a run, in the order they started.

        :param user: The user requesting them.
        :param workflow_history_id: The id of the run.
        :raises AutomationWorkflowHistoryDoesNotExist: If the run doesn't exist or
            is a simulation run.
        """

        workflow_history = self.handler.get_workflow_history(workflow_history_id)
        self._check_can_read(user, workflow_history)
        return self.handler.get_node_histories(
            AutomationNodeHistory.objects.filter(workflow_history=workflow_history)
        )

    def get_node_history_result(
        self, user: AbstractUser, node_history_id: int
    ) -> Union[Dict, List]:
        """
        Returns the result of a step of a run.

        :param user: The user requesting it.
        :param node_history_id: The id of the step of the run.
        :raises AutomationNodeHistoryDoesNotExist: If the step doesn't exist.
        :raises AutomationWorkflowHistoryDoesNotExist: If its run is a simulation run.
        """

        node_history = self.handler.get_node_history(node_history_id)
        self._check_can_read(user, node_history.workflow_history)
        node_result = node_history.node_results.order_by("id").first()
        return node_result.result if node_result else {}

    def request_cancellation(
        self, user: AbstractUser, workflow_history_id: int
    ) -> AutomationWorkflowHistory:
        """
        Requests the cancellation of a running workflow history.

        Whoever can update the workflow can cancel its runs. Runs execute against
        the published clone, so the permission is checked against the editable
        `original_workflow`.

        :param user: The user requesting the cancellation.
        :param workflow_history_id: The id of the run to cancel.
        :raises AutomationWorkflowHistoryDoesNotExist: If the run doesn't exist or
            is a simulation run.
        :raises AutomationWorkflowHistoryNotRunning: If the run already resolved.
        :raises AutomationWorkflowHistoryCancellationAlreadyRequested: If the
            cancellation of the run was already requested.
        :return: The refreshed workflow history.
        """

        workflow_history = self.handler.get_workflow_history(
            workflow_history_id,
            base_queryset=AutomationWorkflowHistory.objects.select_related(
                "original_workflow__automation__workspace"
            ),
        )

        if workflow_history.simulate_until_node_id is not None:
            raise AutomationWorkflowHistoryDoesNotExist(workflow_history_id)

        workflow = workflow_history.original_workflow
        CoreHandler().check_permissions(
            user,
            UpdateAutomationWorkflowOperationType.type,
            workspace=workflow.automation.workspace,
            context=workflow,
        )

        workflow_history = self.handler.request_workflow_history_cancellation(
            workflow_history, user
        )

        automation_workflow_dispatch_cancellation_requested.send(
            self, workflow_history=workflow_history, user=user
        )

        if self.handler.cancel_waiting_workflow_history(workflow_history):
            workflow_history = self.handler.get_workflow_history(workflow_history.id)
            self.handler.ensure_default_response(workflow_history)
            automation_workflow_dispatch_done.send(
                self, workflow_history=workflow_history
            )

        return workflow_history
