import pytest

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationNodeResult,
)
from jadawel.contrib.automation.nodes.exceptions import (
    AutomationNodeMisconfiguredService,
)
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.service import AutomationNodeService
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.core.trash.handler import TrashHandler
from tests.jadawel.contrib.automation.nodes.test_node_dispatch_async import (
    create_workflow,
    create_workflow_history,
)
from tests.jadawel.contrib.automation.nodes.test_wait_node import (
    add_wait_node,
    create_waiting_loop,
    end_wait,
    loop_rows,
    requeue,
)
from tests.jadawel.contrib.automation.run_utils import (
    ChainDropped,
    run_signature,
    run_workflow,
)


def set_goto(goto_node, destination=None, condition=""):
    service = goto_node.service.specific
    service.destination_service_id = destination and destination.service_id
    service.condition = condition
    service.save()
    clear_local()


def add_goto_node(data_fixture, workflow, reference_node, destination, condition=""):
    goto_node = data_fixture.create_automation_node(
        type="goto",
        workflow=workflow,
        reference_node=reference_node,
        position="south",
        output="",
    )
    set_goto(goto_node, destination, condition)
    return AutomationNodeHandler().get_node(goto_node.id)


def create_goto_workflow(data_fixture, condition=""):
    """Trigger, create row, go to the create row step."""

    user = data_fixture.create_user()
    data = create_workflow(data_fixture, user=user)
    data["user"] = user
    data["goto_node"] = add_goto_node(
        data_fixture,
        data["workflow"],
        data["action_node"],
        data["action_node"],
        condition,
    )
    return data


def row_count(data):
    return data["action_table"].get_model().objects.count()


def until_row(data, number):
    """A condition that's true until the create row step made the given row."""

    return f"get('previous_node.{data['action_node'].id}.id') < {number}"


def run(data, **kwargs):
    return run_workflow(data["workflow"], data["workflow_history"], **kwargs)


def update_destination(user, goto_node, destination):
    clear_local()
    return AutomationNodeService().update_node(
        user,
        goto_node.id,
        service={"destination_service_id": destination and destination.service_id},
    )


def destination_of(node):
    return node.service.specific.destination_service_id


@pytest.mark.django_db
def test_goes_back_until_the_condition_is_false(data_fixture):
    data = create_goto_workflow(data_fixture)
    set_goto(data["goto_node"], data["action_node"], until_row(data, 3))

    history = run(data)

    assert (history.status, history.message) == ("success", "")
    assert row_count(data) == 3
    assert history.jump_count == 2
    results = AutomationNodeResult.objects.filter(
        node_history__node_id=data["goto_node"].id
    ).order_by("id")
    assert [r.result["went_back"] for r in results] == [True, True, False]


@pytest.mark.django_db
def test_a_run_that_goes_back_too_often_is_stopped(data_fixture, settings):
    settings.AUTOMATION_MAX_JUMPS_PER_RUN = 5
    data = create_goto_workflow(data_fixture)

    history = run(data)

    assert (history.status, history.halted) == ("error", True)
    assert history.message == (
        "The run was stopped because it went back to an earlier step more than 5 times."
    )
    details = {"code": "too_many_jumps", "values": {"count": 5}}
    assert history.message_details == details
    assert history.node_histories.get(status="error").message_details == details
    assert row_count(data) == 6


@pytest.mark.django_db
def test_the_limit_counts_for_the_whole_run(data_fixture, settings):
    settings.AUTOMATION_MAX_JUMPS_PER_RUN = 5
    data = create_waiting_loop(data_fixture)
    add_goto_node(
        data_fixture,
        data["workflow"],
        data["iterator_child_2_node"],
        data["iterator_child_1_node"],
    )

    history = run(data)

    # The second item doesn't start either.
    assert (history.status, history.halted) == ("error", True)
    assert loop_rows(data) == [6, 6, 0]


@pytest.mark.django_db
@pytest.mark.parametrize("lost_wait", [1, 2, 3, 4])
def test_goes_back_in_a_loop_when_the_broker_lost_the_task(data_fixture, lost_wait):
    data = create_waiting_loop(data_fixture)
    child = data["iterator_child_1_node"]
    rows = "+".join(
        f"if(get('previous_node.{child.id}.id') = {number}, 1, 0)" for number in [1, 3]
    )
    add_goto_node(
        data_fixture,
        data["workflow"],
        data["iterator_child_2_node"],
        child,
        f"({rows}) = 1",
    )
    waits = []

    def lose_one(node_history_id):
        waits.append(node_history_id)
        if len(waits) == lost_wait:
            raise ChainDropped()
        end_wait(node_history_id)

    assert run(data, on_wait=lose_one).status == "started"
    end_wait(waits[-1], late=300)
    [canvas] = requeue()
    run_signature(canvas)

    history = data["workflow_history"]
    history.refresh_from_db()
    assert (history.status, history.message) == ("success", "")
    # Both steps ran twice for each of the two items.
    assert loop_rows(data) == [4, 4, 1]


@pytest.mark.django_db
def test_testing_a_later_step_goes_straight_to_it(data_fixture):
    data = create_goto_workflow(data_fixture)
    history = data["workflow_history"]
    last = add_wait_node(data_fixture, data["workflow"], data["goto_node"], "0")
    history.simulate_until_node = last
    history.save()

    # The history of a simulation is deleted at its end.
    run_signature(AutomationWorkflowHandler().start_workflow(data["workflow"], history))

    assert row_count(data) == 1
    last.service.refresh_from_db()
    assert last.service.sample_data["data"]["seconds"] == 0


@pytest.mark.django_db
def test_only_goes_to_an_earlier_step_of_the_same_loop(data_fixture):
    data = data_fixture.iterator_graph_fixture()
    workflow = data["workflow"]
    user = data_fixture.create_user(workspace=workflow.automation.workspace)
    in_loop = add_goto_node(data_fixture, workflow, data["iterator_child_1_node"], None)
    after_loop = add_goto_node(
        data_fixture, workflow, data["after_iteration_node"], None
    )
    other_workflow_node = create_goto_workflow(data_fixture)["action_node"]

    for goto_node, destination in [
        (in_loop, data["iterator_child_1_node"]),
        (after_loop, data["after_iteration_node"]),
        (after_loop, data["iterator_node"]),
        (after_loop, None),
    ]:
        update_destination(user, goto_node, destination)
        clear_local()
        assert destination_of(AutomationNodeHandler().get_node(goto_node.id)) == (
            destination and destination.service_id
        )

    for goto_node, destination, error in [
        (in_loop, data["iterator_child_2_node"], "must come before"),
        (in_loop, data["iterator_node"], "must come before"),
        (in_loop, in_loop, "must come before"),
        (after_loop, data["iterator_child_1_node"], "must come before"),
        (after_loop, data["trigger_node"], "can't be the trigger"),
        (after_loop, other_workflow_node, "does not exist in this workflow"),
    ]:
        with pytest.raises(AutomationNodeMisconfiguredService, match=error):
            update_destination(user, goto_node, destination)

    with pytest.raises(AutomationNodeMisconfiguredService, match="once this step"):
        clear_local()
        AutomationNodeService().create_node(
            user,
            after_loop.get_type(),
            workflow,
            after_loop.id,
            service={"destination_service_id": data["iterator_node"].service_id},
        )


@pytest.mark.django_db
def test_a_deleted_destination_fails_until_it_is_restored(data_fixture):
    data = create_goto_workflow(data_fixture)
    user, workflow = data["user"], data["workflow"]
    condition = until_row(data, 2)
    wait_node = add_wait_node(data_fixture, workflow, data["action_node"], "0")
    set_goto(data["goto_node"], wait_node)
    automation = workflow.automation
    clear_local()
    AutomationNodeService().delete_node(user, wait_node.id)

    history = run(data)

    assert history.status == "error"
    assert "does not exist in this workflow, or it was deleted" in history.message
    # Changing something else of the step doesn't fail on it.
    clear_local()
    service = {
        "condition": {"formula": condition, "mode": "advanced"},
        "destination_service_id": wait_node.service_id,
    }
    AutomationNodeService().update_node(user, data["goto_node"].id, service=service)
    clear_local()
    TrashHandler.restore_item(user, "automation_node", wait_node.id)
    set_goto(data["goto_node"], wait_node)
    assert update_destination(user, data["goto_node"], wait_node)

    clear_local()
    AutomationNodeService().delete_node(user, wait_node.id)
    TrashHandler.permanently_delete(wait_node)
    clear_local()
    goto_node = AutomationNodeHandler().get_node(data["goto_node"].id)
    assert destination_of(goto_node) is None
    assert automation.workspace_id


@pytest.mark.django_db
def test_copies_go_to_their_own_step(data_fixture):
    data = create_goto_workflow(data_fixture)
    user, workflow = data["user"], data["workflow"]
    data["integration"].application = workflow.automation
    data["integration"].save()

    def check(copy):
        clear_local()
        [action_node, goto_node] = [
            node
            for node in AutomationNodeHandler().get_nodes(copy)
            if node.get_type().type in ("goto", "local_jadawel_create_row")
        ]
        assert destination_of(goto_node) == action_node.service_id
        assert action_node.service_id != data["action_node"].service_id

    check(AutomationWorkflowHandler().duplicate_workflow(workflow))
    clear_local()
    check(AutomationWorkflowHandler().publish(workflow))
    clear_local()
    # A copy of only this step goes to the same step.
    copy = AutomationNodeService().duplicate_node(user, data["goto_node"].id)
    assert destination_of(copy) == data["action_node"].service_id
    # It follows a step that is replaced, and the undo of that.
    clear_local()
    replaced = AutomationNodeService().replace_node(
        user, data["action_node"].id, "http_request"
    )
    clear_local()
    goto_node = AutomationNodeHandler().get_node(data["goto_node"].id)
    assert destination_of(goto_node) == replaced.node.service_id


@pytest.mark.django_db
def test_each_time_a_step_ran_is_in_the_history(data_fixture):
    data = create_goto_workflow(data_fixture)
    set_goto(data["goto_node"], data["action_node"], until_row(data, 2))

    run(data)

    types = [
        history.node.get_type().type
        for history in AutomationNodeHistory.objects.order_by("id")
    ]
    assert types[1:] == ["local_jadawel_create_row", "goto"] * 2


@pytest.mark.django_db
def test_goes_back_in_every_iteration_of_a_loop(data_fixture):
    data = data_fixture.iterator_graph_fixture()
    workflow, child = data["workflow"], data["iterator_child_1_node"]
    data["workflow_history"] = create_workflow_history(
        data_fixture, workflow, data["trigger_table_fields"]
    )
    # True once for each of the two items.
    first_rows = " + ".join(
        f"if(get('previous_node.{child.id}.id') = {number}, 1, 0)" for number in [1, 3]
    )
    goto_node = add_goto_node(
        data_fixture,
        workflow,
        data["iterator_child_2_node"],
        child,
        f"({first_rows}) = 1",
    )

    history = run(data)

    assert (history.status, history.message) == ("success", "")
    assert history.jump_count == 2
    # Both steps in the loop ran twice for each item, the one after the loop once.
    assert loop_rows(data) == [4, 4, 1]
    entries = history.node_histories.filter(node=goto_node).order_by("id")
    assert [
        (entry.iteration_path, entry.node_results.get().result["went_back"])
        for entry in entries
    ] == [("0", True), ("0", False), ("1", True), ("1", False)]


@pytest.mark.django_db
def test_waits_again_each_time_a_run_goes_back(data_fixture):
    data = create_goto_workflow(data_fixture)
    wait_node = add_wait_node(data_fixture, data["workflow"], data["action_node"])
    set_goto(data["goto_node"], data["action_node"], until_row(data, 3))
    rows_at_wait = []

    def on_wait(node_history_id):
        rows_at_wait.append(row_count(data))
        end_wait(node_history_id)

    history = run(data, on_wait=on_wait)

    assert (history.status, history.message) == ("success", "")
    assert history.jump_count == 2
    # Create a row, wait, go back: three times.
    assert rows_at_wait == [1, 2, 3]
    waits = history.node_histories.filter(node=wait_node)
    assert [wait.status for wait in waits] == ["success"] * 3
    assert not waits.filter(resume_state__isnull=False).exists()


@pytest.mark.django_db
def test_a_wait_after_going_back_can_be_cancelled(data_fixture):
    data = create_goto_workflow(data_fixture)
    add_wait_node(data_fixture, data["workflow"], data["action_node"])
    set_goto(data["goto_node"], data["action_node"], until_row(data, 3))
    history = data["workflow_history"]
    waits = []

    def on_wait(node_history_id):
        waits.append(node_history_id)
        if len(waits) == 2:
            clear_local()
            AutomationHistoryHandler().request_workflow_history_cancellation(
                history, data["user"]
            )
        end_wait(node_history_id)

    assert run(data, on_wait=on_wait).status == "cancelled"
    assert (len(waits), row_count(data)) == (2, 2)
    assert history.message_details["code"] == "cancelled_by"
