"""An older image can't delete a step it doesn't know, so `end_waiting_runs` does it."""

from io import StringIO

from django.core.management import call_command
from django.db import transaction

import pytest

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.nodes.models import CoreWaitActionNode
from jadawel.contrib.automation.nodes.service import AutomationNodeService
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.integrations.core.models import CoreWaitService
from jadawel.core.models import Snapshot, TrashEntry
from jadawel.core.trash.handler import TrashHandler
from tests.jadawel.contrib.automation.nodes.test_wait_node import (
    create_waiting_workflow,
)


def run_command(*args):
    clear_local()
    out = StringIO()
    call_command("end_waiting_runs", *args, stdout=out)
    clear_local()
    return out.getvalue()


def publish(workflow):
    clear_local()
    workflow.refresh_from_db()
    with transaction.atomic():
        published = AutomationWorkflowHandler().publish(workflow)
    clear_local()
    return published


def has_step(workflow):
    return CoreWaitActionNode.objects_and_trash.filter(workflow=workflow).exists()


def types_in_order(workflow):
    clear_local()
    workflow.refresh_from_db()
    graph = workflow.get_graph()
    node, types = workflow.get_trigger(), []
    while node is not None:
        types.append(node.get_type().type)
        node = next(iter(graph.get_next_nodes(node)), None)
    return types


@pytest.mark.django_db
def test_removes_only_the_steps_nobody_uses(data_fixture):
    data = create_waiting_workflow(data_fixture, publish=True)
    earlier, workflow = data["published"], data["workflow"]
    live = publish(workflow)
    in_editor = create_waiting_workflow(data_fixture)["workflow"]
    trashed = create_waiting_workflow(data_fixture)
    AutomationNodeService().delete_node(trashed["user"], trashed["wait_node"].id)
    assert has_step(earlier) and has_step(live)

    output = run_command("--remove-steps")
    assert (
        "Would permanently remove:\n  1 steps in the trash\n"
        "  1 steps in earlier versions and test runs"
    ) in output
    assert "Can be removed with --remove-steps:\n  1 steps in the trash" in (
        run_command("--yes")
    )
    assert CoreWaitActionNode.objects_and_trash.count() == 5

    output = run_command("--remove-steps", "--yes")

    assert "Permanently removed:\n  1 steps in the trash\n  1 steps in ea" in output
    assert has_step(workflow) and has_step(live) and has_step(in_editor)
    assert CoreWaitActionNode.objects_and_trash.count() == 3
    assert CoreWaitService.objects.count() == 3
    assert not TrashEntry.objects.filter(trash_item_type="automation_node").exists()
    live.refresh_from_db()
    assert live.state == "live"
    # The rest of the earlier version, and its history, is still there.
    assert types_in_order(earlier) == [
        type_name for type_name in types_in_order(live) if type_name != "wait"
    ]
    # Raises when it was deleted.
    data["workflow_history"].refresh_from_db()
    # What is left is for a person to remove.
    listed = [line for line in output.splitlines() if line.startswith("  workflow ")]
    assert len(listed) == 2
    assert f"workflow {workflow.id} " in listed[0] and "editor, published" in listed[0]
    assert f"workflow {in_editor.id} " in listed[1] and ": editor" in listed[1]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "what,trash_type,count",
    [
        ("workflow", "automation_workflow", 2),
        # The published versions of an automation are deleted when it's trashed.
        ("automation", "automation", 1),
        ("workspace", "workspace", 2),
    ],
)
def test_removes_the_steps_of_what_is_in_the_trash(
    data_fixture, what, trash_type, count
):
    data = create_waiting_workflow(data_fixture, publish=True)
    workflow, live = data["workflow"], data["published"]
    automation = workflow.automation
    workspace = automation.workspace
    item = {"workflow": workflow, "automation": automation, "workspace": workspace}
    TrashHandler.trash(
        data["user"],
        workspace,
        None if what == "workspace" else automation,
        item[what],
    )
    workflow.simulate_until_node = data["wait_node"]
    workflow.save()

    output = run_command("--remove-steps", "--yes")

    assert f"Permanently removed:\n  {count} steps in the trash" in output
    assert "0 workflows with" in output
    assert not CoreWaitActionNode.objects_and_trash.exists()
    # It can still be restored, but has to be published again.
    TrashHandler.restore_item(data["user"], trash_type, item[what].id)
    assert "wait" not in types_in_order(workflow)
    if count == 2:
        live.refresh_from_db()
        assert live.state == "disabled"


@pytest.mark.django_db
@pytest.mark.parametrize("state", ["paused", "disabled"])
def test_a_published_version_that_does_not_run_is_kept(data_fixture, state):
    live = create_waiting_workflow(data_fixture, publish=True)["published"]
    live.state = state
    live.save()

    output = run_command("--remove-steps", "--yes")

    assert has_step(live)
    assert "editor, published" in output


@pytest.mark.django_db
def test_a_snapshot_is_kept_unless_its_automation_is_in_the_trash(data_fixture):
    source = create_waiting_workflow(data_fixture)
    copy = create_waiting_workflow(data_fixture)["workflow"]
    copy.automation.workspace = None
    copy.automation.save()
    automation = source["workflow"].automation
    Snapshot.objects.create(
        name="Before",
        snapshot_from_application=automation,
        snapshot_to_application=copy.automation,
    )

    output = run_command("--remove-steps", "--yes")
    assert f"snapshot 'Before' of automation {automation.id}" in output
    assert has_step(copy)

    TrashHandler.trash(source["user"], automation.workspace, automation, automation)
    run_command("--remove-steps", "--yes")
    assert not CoreWaitActionNode.objects_and_trash.exists()
