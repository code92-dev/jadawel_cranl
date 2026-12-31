"""What the "Start another workflow" step needs to know about workflows."""

import json
from typing import Any, Dict, Optional, Tuple

from django.contrib.auth.models import AbstractUser

from arabase.run_messages import run_message, stored_message
from jadawel.contrib.automation.history.constants import HistoryStatusChoices
from jadawel.contrib.automation.history.models import AutomationWorkflowHistory
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.exceptions import (
    AutomationWorkflowDoesNotExist,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.contrib.automation.workflows.operations import (
    UpdateAutomationWorkflowOperationType,
)
from jadawel.contrib.integrations.core.models import CoreStartWorkflowService
from jadawel.core.handler import CoreHandler
from jadawel.core.registries import ImportExportConfig
from jadawel.core.services.exceptions import (
    RemoteBusyDispatchException,
    ServiceImproperlyConfiguredDispatchException,
)

# The targets of the services of an import. They can only be set once the workflows were
# imported, and those can be in an automation that is imported later.
PENDING_TARGETS = "start_workflow_services"


def can_start_workflow(user: AbstractUser, workflow_id: int) -> bool:
    """
    Whether the user may let a step start the workflow. That needs the permission to
    test it, which runs it too.
    """

    # A trashed one isn't refused. An undo can put it back, and it can be restored.
    workflow = (
        AutomationWorkflow.objects_and_trash.filter(id=workflow_id)
        .select_related("automation__workspace")
        .first()
    )
    # The published copies have no workspace, and can't be chosen.
    workspace = workflow and workflow.automation.workspace
    if workspace is None:
        return False

    return CoreHandler().check_permissions(
        user,
        UpdateAutomationWorkflowOperationType.type,
        workspace=workspace,
        context=workflow,
        raise_permission_exceptions=False,
    )


def start_other_workflow(
    current: AutomationWorkflow, workflow_id: Optional[int], payload: Any
) -> Tuple[AutomationWorkflow, Optional[AutomationWorkflowHistory]]:
    """
    Starts the published version of a workflow. It can refuse to start, see
    `check_started`.

    :param current: The workflow that starts it.
    :param workflow_id: The workflow to start.
    :param payload: What a workflow that starts with a web request receives as the body
        of that request.
    :raises ServiceImproperlyConfiguredDispatchException: If it can't be started.
    :return: The workflow, and its run or refusal. A refusal isn't always stored.
    """

    handler = AutomationWorkflowHandler()
    try:
        if workflow_id is None:
            raise AutomationWorkflowDoesNotExist()
        # The published copy of a workflow that starts itself points to that copy.
        target = handler.get_workflow(workflow_id).get_original()
        workspace_id = current.get_original().automation.workspace_id
        if target.automation.workspace_id != workspace_id:
            raise AutomationWorkflowDoesNotExist()
    except AutomationWorkflowDoesNotExist as e:
        raise ServiceImproperlyConfiguredDispatchException(
            run_message(
                "start_not_found",
                "The workflow to start is not chosen, or it was deleted.",
            )
        ) from e

    published = handler.get_published_workflow(target, with_cache=False)
    if published is None or published.state != WorkflowState.LIVE:
        raise ServiceImproperlyConfiguredDispatchException(
            run_message(
                "start_not_published",
                'The workflow to start, "{workflow}", is not published, or it is '
                "paused or disabled.",
                workflow=target.name,
            )
        )

    trigger = published.get_trigger()
    trigger_type = trigger and trigger.get_type().type
    if trigger_type not in ("http_trigger", "periodic"):
        raise ServiceImproperlyConfiguredDispatchException(
            run_message(
                "start_not_startable",
                'The workflow to start, "{workflow}", can only be started by its own '
                "event. Only a workflow that starts on a schedule or with a web request "
                "can be started by another one.",
                workflow=target.name,
            )
        )

    history = handler.async_start_workflow(
        published,
        _get_web_request(payload) if trigger_type == "http_trigger" else None,
    )
    return target, history


def check_started(
    workflow: AutomationWorkflow, history: Optional[AutomationWorkflowHistory]
) -> None:
    """
    :param workflow: The workflow that had to start.
    :param history: Its run, or its refusal if that was stored.
    :raises ServiceImproperlyConfiguredDispatchException: If it refused to start.
    :raises RemoteBusyDispatchException: If it refused to start right now.
    """

    if history is None or history.status == HistoryStatusChoices.ERROR:
        raise RemoteBusyDispatchException(
            run_message(
                "start_refused_now",
                'The workflow "{workflow}" can\'t be started right now. {reason}',
                workflow=workflow.name,
                reason=stored_message(history)
                if history
                else run_message("ran_too_often", "It ran too often."),
            )
        )
    if history.status != HistoryStatusChoices.STARTED:
        raise ServiceImproperlyConfiguredDispatchException(
            run_message(
                "start_refused",
                'The workflow "{workflow}" can\'t be started. {reason}',
                workflow=workflow.name,
                reason=stored_message(history),
            )
        )


def _get_web_request(payload: Any) -> Dict[str, Any]:
    """Returns the event of a web request with the payload as its body."""

    if isinstance(payload, str):
        raw_body, body = payload, payload
        try:
            parsed = json.loads(payload)
        except ValueError:
            pass
        else:
            if isinstance(parsed, (dict, list)):
                body = parsed
    else:
        raw_body, body = json.dumps(payload, ensure_ascii=False), payload

    return {
        "method": "POST",
        "headers": {},
        "query_params": {},
        "body": body,
        "raw_body": raw_body,
        "remote_addr": "",
        "user_agent": "",
    }


def import_started_workflows(
    workflow: AutomationWorkflow,
    id_mapping: Dict[str, Any],
    import_export_config: Optional[ImportExportConfig] = None,
) -> None:
    """
    Sets which workflow the imported services start. In a copy of several workflows
    that's the copy, otherwise it's the same one, if the copy stays in its workspace.

    :param workflow: The workflow whose nodes were just imported.
    """

    pending = id_mapping.get(PENDING_TARGETS)
    if not pending:
        return

    # Not `get`, a mapping can answer with the id itself for what it doesn't know.
    imported_ids = dict(id_mapping.get("automation_workflows", {}).items())
    for service_id, exported_id in list(pending.items()):
        if exported_id in imported_ids:
            target_id = imported_ids[exported_id]
            del pending[service_id]
        elif getattr(import_export_config, "is_duplicate", False):
            # Stays pending, its copy can still be imported.
            workspace_id = workflow.automation.workspace_id
            in_workspace = AutomationWorkflow.objects_and_trash.filter(id=exported_id)
            if workspace_id is not None:
                # The automation of a snapshot has no workspace.
                in_workspace = in_workspace.filter(
                    automation__workspace_id=workspace_id
                )
            if not in_workspace.exists():
                continue
            target_id = exported_id
        else:
            continue
        CoreStartWorkflowService.objects.filter(id=service_id).update(
            workflow_id=target_id
        )
