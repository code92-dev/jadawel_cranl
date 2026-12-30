from dataclasses import dataclass
from typing import Any, Literal, NewType, TypeAlias, TypedDict

from django.db import models

from jadawel.contrib.automation.nodes.models import AutomationActionNode, AutomationNode

AutomationNodeForUpdate = NewType("AutomationNodeForUpdate", AutomationNode)


class NodePosition(models.TextChoices):
    SOUTH = "south", "South"
    CHILD = "child", "Child"


NodePositionType = Literal["south", "child"]

NodePositionTriplet: TypeAlias = tuple[AutomationNode | None, NodePositionType, str]


@dataclass
class UpdatedAutomationNode:
    node: AutomationNode
    original_values: dict[str, Any]
    new_values: dict[str, Any]


@dataclass
class ReplacedAutomationNode:
    node: AutomationNode
    original_node_id: int
    original_node_type: str


@dataclass
class AutomationNodeMove:
    # The node we're trying to move.
    node: AutomationActionNode
    previous_reference_node: AutomationActionNode | None
    previous_position: NodePositionType
    previous_output: str


@dataclass
class NodeDispatchRetry:
    """
    Returned by `AutomationNodeHandler.dispatch_node` when the attempt failed and the
    node must be dispatched again. The Celery task schedules that next attempt.
    """

    # The attempt that must be made next, 2 for the first retry.
    next_attempt: int
    # Seconds to wait before that attempt.
    countdown: int


@dataclass
class NodeDispatchDropped:
    """
    Returned by `AutomationNodeHandler.dispatch_node` when another task already made this
    attempt. Nothing that follows it in the chain may run either.
    """


@dataclass
class NodeResumeLater:
    """
    Returned by `AutomationNodeHandler.resume_waiting_node` when it isn't time yet. The
    Celery task comes back after `countdown` seconds.
    """

    countdown: int


@dataclass
class NodeResumeDropped:
    """
    Returned by `AutomationNodeHandler.resume_waiting_node` when the task has nothing to
    do anymore, because another one took the node or because the run is over. Nothing
    that follows it in the chain may run either.
    """


class AutomationNodeDict(TypedDict):
    id: int
    type: str
    label: str
    service: dict
    workflow_id: int
    on_failure: str
    max_retries: int
    retry_condition: dict
