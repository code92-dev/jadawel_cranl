from datetime import timedelta

from django.utils import timezone

from celery.canvas import Signature

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.models import AutomationNodeHistory
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.types import (
    NodeDispatchDropped,
    NodeDispatchRetry,
    NodeResumeDropped,
    NodeResumeLater,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler


class ChainDropped(Exception):
    """What follows in the canvas must not run, like after Celery's `Ignore`."""


def end_wait(node_history_id, late=1):
    """Makes the wait of a node end the given number of seconds ago."""

    AutomationNodeHistory.objects.filter(id=node_history_id).update(
        resume_at=timezone.now() - timedelta(seconds=late)
    )


def _run(signature, on_wait, on_retry):
    if signature is None:
        return

    assert isinstance(signature, Signature)

    if hasattr(signature, "tasks"):
        for task in signature.tasks:
            _run(task, on_wait, on_retry)
        return

    clear_local()
    handler = AutomationNodeHandler()
    kwargs = dict(signature.kwargs)

    if signature.task.endswith(".resume_waiting_node_celery_task"):
        on_wait(*signature.args)
        clear_local()
        result = handler.resume_waiting_node(*signature.args)
        assert not isinstance(result, NodeResumeLater)
        if isinstance(result, NodeResumeDropped):
            raise ChainDropped()
        _run(result, on_wait, on_retry)
    elif signature.task.endswith(".dispatch_node_celery_task"):
        result = handler.dispatch_node(*signature.args, **kwargs)
        while isinstance(result, NodeDispatchRetry):
            on_retry(result)
            clear_local()
            kwargs["attempt"] = result.next_attempt
            result = handler.dispatch_node(*signature.args, **kwargs)
        if isinstance(result, NodeDispatchDropped):
            raise ChainDropped()
        _run(result, on_wait, on_retry)
    else:
        signature.type.run(*signature.args, **kwargs)


def ignore(*args):
    pass


def run_signature(signature, on_wait=end_wait, on_retry=ignore):
    """
    Runs a canvas of the automation runner step by step, the way a worker does. The
    eager mode of Celery can't be used, because it doesn't continue a chain after one
    of its tasks was retried.

    :param on_wait: Called with the id of the node history when a node waits. The wait
        ends at once by default. It can raise `ChainDropped`, as if the broker lost the
        task.
    :param on_retry: The same for a node that is tried again.
    """

    try:
        _run(signature, on_wait, on_retry)
    except ChainDropped:
        pass


def run_workflow(workflow, workflow_history, on_wait=end_wait, on_retry=ignore):
    """Runs a whole workflow, and returns its refreshed history."""

    run_signature(
        AutomationWorkflowHandler().start_workflow(workflow, workflow_history),
        on_wait,
        on_retry,
    )
    clear_local()
    workflow_history.refresh_from_db()
    return workflow_history
