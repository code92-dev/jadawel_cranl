"""Ends the workflow runs an image from before the wait and retry steps can't finish.

Such an image doesn't know the tasks these runs are waiting for, so they would stay
"started" and count towards the limit of runs. An older image also can't open a workflow
with a type of step that didn't exist yet, so the workflows that have one are listed. This
runs with the new image, just before the older one is deployed.
"""

from collections import defaultdict

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from jadawel.contrib.automation.history.constants import HistoryStatusChoices
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.nodes.models import AutomationNode
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.workflows.constants import WorkflowState

# The types of steps that were added, the oldest first.
ADDED_STEPS = [
    "wait",
    "goto",
    "start_workflow",
    "local_jadawel_create_rows",
    "local_jadawel_update_rows",
]

REASON = (
    "The run was stopped because an older version of Jadawel, which can't go on with "
    "it, was put back."
)


class Command(BaseCommand):
    help = (
        "Ends the workflow runs that wait or that have to try a step again, and lists "
        "the workflows with a type of step that an older image may not know. Run it just "
        "before going back to an older image."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Really end the runs. Without it only the numbers are shown.",
        )

    def handle(self, *args, **options):
        runs = {
            status: AutomationWorkflowHistory.objects.filter(
                id__in=self._get_nodes(status).values("workflow_history_id")
            )
            for status in (HistoryStatusChoices.WAITING, HistoryStatusChoices.RETRIED)
        }
        waiting, retrying = [list(queryset) for queryset in runs.values()]

        if options["yes"]:
            for run in waiting + retrying:
                self._end(run)

        self.stdout.write("Ended:" if options["yes"] else "Would end:")
        self.stdout.write(f"  {len(waiting)} waiting runs")
        self.stdout.write(f"  {len(retrying)} runs that try a step again")
        if not options["yes"]:
            self.stdout.write("Nothing was changed. Run it again with --yes to do so.")

        self._list_workflows()

    def _get_nodes(self, status):
        # A retry that was made has no resume state anymore.
        return AutomationNodeHistory.objects.filter(
            status=status, resume_state__isnull=False
        )

    @transaction.atomic
    def _end(self, run):
        AutomationHistoryHandler().halt_workflow_history(
            run, REASON, status=HistoryStatusChoices.CANCELLED
        )
        AutomationNodeHistory.objects.filter(
            workflow_history=run, resume_state__isnull=False
        ).update(
            status=HistoryStatusChoices.CANCELLED,
            message=REASON,
            completed_on=timezone.now(),
            resume_state=None,
        )

    def _list_workflows(self):
        places = defaultdict(set)
        steps = defaultdict(set)
        for step, node in self._get_added_steps():
            original = node.workflow.automation.published_from
            if node.trashed:
                place = "trash"
            elif original is None:
                place = "editor"
            elif node.workflow.state == WorkflowState.LIVE:
                place = "published"
            else:
                place = "earlier version or test run"
            places[original or node.workflow].add(place)
            steps[original or node.workflow].add(step)

        self.stdout.write(
            f"{len(places)} workflows with a step an older image may not know:"
        )
        for workflow in sorted(places, key=lambda workflow: workflow.id):
            self.stdout.write(
                f"  workflow {workflow.id} of automation {workflow.automation_id}, "
                f"workspace {workflow.automation.workspace_id}: "
                f"{', '.join(sorted(places[workflow]))} "
                f"({', '.join(sorted(steps[workflow], key=ADDED_STEPS.index))})"
            )

    def _get_added_steps(self):
        for step in ADDED_STEPS:
            model = automation_node_type_registry.get(step).model_class
            nodes = AutomationNode.objects_and_trash.filter(
                id__in=model.objects_and_trash.values("automationnode_ptr_id")
            )
            for node in nodes.select_related(
                "workflow__automation__published_from__automation"
            ):
                yield step, node
