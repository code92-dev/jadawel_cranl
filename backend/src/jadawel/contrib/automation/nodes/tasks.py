from datetime import timedelta
from typing import Dict, Optional

from celery.canvas import Signature
from celery.exceptions import Ignore

from jadawel.config.celery import app
from jadawel.core.db import atomic_with_retry_on_deadlock


@app.task(
    name="jadawel.contrib.automation.nodes.tasks.dispatch_node_celery_task",
    bind=True,
    queue="automation_workflow",
    # The number of retries is limited by the node itself. The default of Celery
    # would refuse the fourth retry.
    max_retries=None,
)
def dispatch_node_celery_task(
    self,
    node_id: int,
    history_id: int,
    current_iterations: Optional[Dict[int, int]] = None,
    attempt: int = 1,
) -> Signature | None:
    from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
    from jadawel.contrib.automation.nodes.types import (
        NodeDispatchDropped,
        NodeDispatchRetry,
    )

    # The atomic context should only wrap the dispatch_node() call. If
    # it also wraps `self.replace()`, which internally raises `Ignore`,
    # the rollback will cause the node result to not be persisted.
    @atomic_with_retry_on_deadlock()
    def _dispatch():
        return AutomationNodeHandler().dispatch_node(
            node_id,
            history_id,
            current_iterations=current_iterations,
            attempt=attempt,
        )

    result = _dispatch()

    if isinstance(result, NodeDispatchRetry):
        # This raises, so it must stay outside of the atomic block for the history
        # of the failed attempt to be kept. The new task takes the place of this one
        # in the chain of the run, so what follows the node waits for it.
        raise self.retry(
            countdown=result.countdown,
            kwargs={**(self.request.kwargs or {}), "attempt": result.next_attempt},
        )

    if isinstance(result, NodeDispatchDropped):
        # Also drops the rest of the chain, which returning would start.
        raise Ignore()

    # When result is a Signature (chord, group, etc), it represents the next
    # node that needs to be dispatched as an async task.
    #
    # We call `self.replace()` which internally calls `.delay()` then
    # raises `Ignore` to signal to Celery that the current task should be
    # replaced. This results in the signature (next node) to be picked up
    # by a worker (which again calls dispatch_node_celery_task).
    if isinstance(result, Signature):
        return self.replace(result)

    return None


@app.task(
    name="jadawel.contrib.automation.nodes.tasks.resume_waiting_node_celery_task",
    bind=True,
    queue="automation_workflow",
    # Comes back until the wait is over, however many times that takes.
    max_retries=None,
)
def resume_waiting_node_celery_task(self, node_history_id: int) -> Signature | None:
    """
    Goes on with a node that was waiting, or comes back later if it isn't time yet.
    """

    from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
    from jadawel.contrib.automation.nodes.types import (
        NodeResumeDropped,
        NodeResumeLater,
    )

    # `retry`, `Ignore` and `replace` raise, so they must stay outside of this block.
    @atomic_with_retry_on_deadlock()
    def _resume():
        return AutomationNodeHandler().resume_waiting_node(node_history_id)

    result = _resume()

    if isinstance(result, NodeResumeLater):
        # The message keeps the rest of the chain of the run.
        raise self.retry(countdown=result.countdown)

    if isinstance(result, NodeResumeDropped):
        # Also drops the rest of the chain, which returning would start.
        raise Ignore()

    if isinstance(result, Signature):
        return self.replace(result)

    return None


@app.task(
    name="jadawel.contrib.automation.nodes.tasks.requeue_overdue_nodes",
    queue="automation_workflow",
)
def requeue_overdue_nodes():
    """
    Makes sure that a run that waits or retries goes on when the broker lost its task.
    """

    from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler

    AutomationNodeHandler().requeue_overdue_nodes()


@app.on_after_finalize.connect
def setup_waiting_node_tasks(sender, **kwargs):
    sender.add_periodic_task(timedelta(minutes=1), requeue_overdue_nodes.s())
