"""Finds and removes the workflow steps an older image doesn't know.

An older image can't delete such a step, or anything that has one. So one step in the
trash, in an earlier published version or in a test run is enough to stop its clean-up of
the whole trash, or the next publication of the workflow. Used by `end_waiting_runs`.
"""

from django.db import transaction

from jadawel.contrib.automation.models import Automation
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.automation.workflows.models import AutomationWorkflow
from jadawel.core.cache import global_cache
from jadawel.core.models import Snapshot, TrashEntry
from jadawel.core.trash.handler import TrashHandler

# The types of steps that were added, the oldest first.
ADDED_STEPS = [
    "wait",
    "goto",
    "start_workflow",
    "local_jadawel_create_rows",
    "local_jadawel_update_rows",
]

TRASH = "trash"
EDITOR = "editor"
PUBLISHED = "published"
EARLIER = "earlier version or test run"

# A person has to remove the steps in the other places, because workflows use them.
REMOVABLE = [TRASH, EARLIER]


def is_trashed(workflow):
    automation = workflow.automation
    workspace = automation.workspace
    return (
        workflow.trashed
        or automation.trashed
        or (workspace is not None and workspace.trashed)
    )


def get_place(node):
    """Tells in which kind of workflow a step is."""

    workflow = node.workflow
    automation = workflow.automation
    original = automation.published_from

    if node.trashed or is_trashed(original or workflow):
        return TRASH

    snapshot = Snapshot.objects.filter(snapshot_to_application=automation.id).first()
    if snapshot is not None:
        source = snapshot.snapshot_from_application
        if source.trashed or (source.workspace and source.workspace.trashed):
            # Is deleted together with the automation.
            return TRASH
        return f"snapshot {snapshot.name!r} of automation {source.id}"

    if original is None:
        return EDITOR
    # The last version counts as the published one while it's paused or disabled too.
    last_version = (
        Automation.objects_and_trash.filter(published_from=original)
        .exclude(workflows__state=WorkflowState.TEST_CLONE)
        .order_by("-id")
        .first()
    )
    if workflow.state == WorkflowState.LIVE or automation == last_version:
        return PUBLISHED
    return EARLIER


def get_removable_nodes():
    """Returns the steps nobody uses anymore, with the place of each."""

    nodes = []
    for step in ADDED_STEPS:
        model = automation_node_type_registry.get(step).model_class
        for node in AutomationNode.objects_and_trash.filter(
            id__in=model.objects_and_trash.values("automationnode_ptr_id")
        ).select_related("workflow__automation__published_from__automation"):
            if (place := get_place(node)) in REMOVABLE:
                nodes.append((node, place))
    return nodes


@transaction.atomic
def remove_node(node):
    """
    Permanently deletes the step, its service, its trash entry and its entries in the
    history. The steps after it are connected to the one before it.
    """

    # Not the instance of the node, which has the graph from before the last removal.
    workflow = AutomationWorkflow.objects_and_trash.select_for_update(of=("self",)).get(
        id=node.workflow_id
    )
    # Otherwise the workflow is deleted along.
    AutomationWorkflow.objects_and_trash.filter(simulate_until_node=node.id).update(
        simulate_until_node=None
    )
    workflow.simulate_until_node = None
    workflow.get_graph().remove(node)

    original = workflow.automation.published_from
    if original is not None and workflow.state in (
        WorkflowState.LIVE,
        WorkflowState.PAUSED,
    ):
        # Its original is in the trash. Restoring that must not start a workflow that,
        # for example, doesn't wait anymore, before a person looked at it.
        workflow.state = WorkflowState.DISABLED
        workflow.save(update_fields=["state"])

        global_cache.invalidate(
            AutomationWorkflowHandler()._get_published_workflow_cache_key(original.id)
        )

    TrashEntry.objects.filter(
        trash_item_type="automation_node", trash_item_id=node.id
    ).delete()
    TrashHandler.permanently_delete(node)
    AutomationNodeHandler().invalidate_node_cache(workflow)
