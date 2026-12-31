"""
Runs can start each other: a step starts another workflow, or changes a row that a
workflow listens to. Every run knows how many runs came before it, so that workflows that
start each other in a circle stop.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings

from arabase.run_messages import run_message
from jadawel.contrib.automation.workflows.exceptions import (
    AutomationWorkflowChainTooLong,
)

_chain_depth: ContextVar[int] = ContextVar("automation_chain_depth", default=0)


def get_chain_depth() -> int:
    """
    Returns how many runs, one started by the other, come before a run that starts now.
    """

    return _chain_depth.get()


@contextmanager
def chain_depth(depth: int):
    """Everything that starts a run in this context starts it at the given depth."""

    token = _chain_depth.set(depth)
    try:
        yield
    finally:
        _chain_depth.reset(token)


def check_chain_length() -> None:
    """
    :raises AutomationWorkflowChainTooLong: If no run may start now, because too many
        came before it.
    """

    maximum = settings.AUTOMATION_MAX_CHAIN_LENGTH
    if get_chain_depth() >= maximum:
        raise AutomationWorkflowChainTooLong(
            run_message(
                "chain_too_long",
                "The run was not started because workflows can start each other in a "
                "chain of {count} runs at most.",
                count=maximum,
            )
        )
