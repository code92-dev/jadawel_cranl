from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.utils import timezone

import pytest
from celery.exceptions import Ignore, Retry

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.api.workflows.serializers import (
    AutomationNodeHistorySerializer,
)
from jadawel.contrib.automation.history.exceptions import (
    AutomationWorkflowHistoryNotRunning,
)
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.history.service import AutomationHistoryService
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.tasks import resume_waiting_node_celery_task
from jadawel.contrib.automation.nodes.types import NodeResumeDropped, NodeResumeLater
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.automation.workflows.tasks import handle_workflow_dispatch_done
from jadawel.core.services.registries import service_type_registry
from jadawel.core.trash.handler import TrashHandler
from tests.jadawel.contrib.automation.nodes.test_node_dispatch_async import (
    create_workflow,
    create_workflow_history,
)
from tests.jadawel.contrib.automation.run_utils import (
    ChainDropped,
    end_wait,
    run_signature,
    run_workflow,
)

HANDLER_PATH = "jadawel.contrib.automation.nodes.handler"


def add_wait_node(data_fixture, workflow, reference_node, seconds="60"):
    wait_node = data_fixture.create_automation_node(
        type="wait",
        workflow=workflow,
        reference_node=reference_node,
        position="south",
        output="",
    )
    service = wait_node.service.specific
    service.seconds = seconds
    service.save()
    return AutomationNodeHandler().get_node(wait_node.id)


def create_waiting_workflow(data_fixture, seconds="60", publish=False):
    """Trigger, wait, create row."""

    user = data_fixture.create_user()
    data = create_workflow(data_fixture, user=user)
    data["user"] = user
    data["wait_node"] = add_wait_node(
        data_fixture, data["workflow"], data["trigger_node"], seconds
    )
    if publish:
        # An integration is only copied if it's part of the automation.
        data["integration"].application = data["workflow"].automation
        data["integration"].save()
        published = AutomationWorkflowHandler().publish(data["workflow"])
        clear_local()
        data["published"] = published
        history = data["workflow_history"]
        history.workflow = published
        history.save()
    return data


def run(data, on_wait=end_wait):
    workflow = data.get("published") or data["workflow"]
    return run_workflow(workflow, data["workflow_history"], on_wait)


def suspend(data):
    """Runs until the wait, and returns the history of the waiting node."""

    def lose_task(node_history_id):
        raise ChainDropped()

    run(data, on_wait=lose_task)
    return AutomationNodeHistory.objects.get(status="waiting")


def requeue():
    """Runs the periodic task and returns the canvases it scheduled."""

    clear_local()
    with patch(f"{HANDLER_PATH}.transaction.on_commit") as mock_on_commit:
        AutomationNodeHandler().requeue_overdue_nodes()
    clear_local()
    return [call.args[0].__self__ for call in mock_on_commit.call_args_list]


def created_rows(data):
    return data["action_table"].get_model().objects.count()


@pytest.mark.parametrize(
    "value,expected",
    [
        ("60", 60),
        (60, 60),
        ("60.00", 60),
        (Decimal("60"), 60),
        (0, 0),
        (timedelta(minutes=2), 120),
        ("", None),
        (None, None),
        (True, None),
        ("soon", None),
        ("1.5", None),
        (-1, None),
        ("NaN", None),
        ("1e999999999", None),
        (21601, None),
    ],
)
def test_only_a_whole_number_of_seconds_within_the_limit_is_accepted(value, expected):
    from django.core.exceptions import ValidationError

    service_type = service_type_registry.get("wait")
    if expected is None:
        with pytest.raises(ValidationError):
            service_type.ensure_seconds(value)
    else:
        assert service_type.ensure_seconds(value) == expected


@pytest.mark.django_db
def test_a_run_waits_and_goes_on(data_fixture):
    data = create_waiting_workflow(data_fixture)
    seen = {}

    def on_wait(node_history_id):
        node_history = AutomationNodeHistory.objects.get(id=node_history_id)
        seen["status"] = node_history.status
        seen["resume_at"] = node_history.resume_at
        seen["run"] = node_history.workflow_history.status
        seen["rows"] = created_rows(data)
        seen["api"] = AutomationNodeHistorySerializer(node_history).data["resume_at"]
        end_wait(node_history_id)

    history = run(data, on_wait)

    assert (seen["status"], seen["run"], seen["rows"]) == ("waiting", "started", 0)
    assert seen["api"] is not None
    assert (
        timedelta(seconds=50)
        < seen["resume_at"] - history.started_on
        < timedelta(seconds=90)
    )

    assert history.status == "success"
    assert created_rows(data) == 1
    node_history = AutomationNodeHistory.objects.get(node_id=data["wait_node"].id)
    assert node_history.status == "success"
    assert node_history.resume_state is None
    assert node_history.node_results.get().result["seconds"] == 60


@pytest.mark.django_db
def test_the_task_of_a_wait_never_stays_in_the_broker_for_long(data_fixture):
    data = create_waiting_workflow(data_fixture, seconds="7200")
    handler = AutomationNodeHandler()
    wait = (data["wait_node"].id, data["workflow_history"].id)

    signature = handler.dispatch_node(*wait)

    assert signature.options["countdown"] == 600
    node_history_id = signature.args[0]
    result = handler.resume_waiting_node(node_history_id)
    assert result == NodeResumeLater(countdown=600)

    AutomationNodeHistory.objects.filter(id=node_history_id).update(
        resume_at=timezone.now() + timedelta(seconds=30)
    )
    assert handler.resume_waiting_node(node_history_id).countdown in (29, 30)

    # The task keeps its place in the chain by retrying itself.
    with (
        patch.object(resume_waiting_node_celery_task, "retry", side_effect=Retry()),
        pytest.raises(Retry),
    ):
        resume_waiting_node_celery_task(node_history_id)


@pytest.mark.django_db
def test_a_duplicate_task_does_nothing(data_fixture):
    data = create_waiting_workflow(data_fixture)
    node_history = suspend(data)
    end_wait(node_history.id)
    clear_local()

    handler = AutomationNodeHandler()
    assert handler.resume_waiting_node(node_history.id) is not None
    assert handler.resume_waiting_node(node_history.id) == NodeResumeDropped()
    # It also drops what follows it in the chain.
    with pytest.raises(Ignore):
        resume_waiting_node_celery_task.run(node_history.id)


@pytest.mark.django_db
def test_no_wait_for_zero_seconds_or_a_simulation(data_fixture):
    data = create_waiting_workflow(data_fixture, seconds="0")

    def on_wait(node_history_id):
        raise AssertionError("There must be no wait.")

    assert run(data, on_wait).status == "success"

    data = create_waiting_workflow(data_fixture)
    history = data["workflow_history"]
    history.simulate_until_node = data["wait_node"]
    history.save()
    run_signature(
        AutomationWorkflowHandler().start_workflow(data["workflow"], history), on_wait
    )

    service = data["wait_node"].service.specific
    service.refresh_from_db()
    assert service.sample_data["data"]["seconds"] == 60
    assert "pending" not in service.sample_data
    assert not AutomationWorkflowHistory.objects.filter(id=history.id).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("seconds", ["'soon'", "", "21601"])
def test_an_invalid_wait_fails_the_run(data_fixture, seconds):
    data = create_waiting_workflow(data_fixture, seconds=seconds)

    history = run(data)

    assert history.status == "error"
    assert "seconds" in history.message
    assert created_rows(data) == 0


@pytest.mark.django_db
def test_a_wait_past_the_time_limit_of_the_run_fails_at_once(data_fixture):
    data = create_waiting_workflow(data_fixture)
    AutomationWorkflowHistory.objects.filter(id=data["workflow_history"].id).update(
        started_on=timezone.now() - timedelta(hours=23, minutes=59, seconds=30)
    )

    history = run(data)

    assert history.status == "error"
    assert "time limit" in history.message


@pytest.mark.django_db
def test_a_run_that_takes_too_long_is_stopped_before_its_next_node(data_fixture):
    data = create_waiting_workflow(data_fixture)

    def on_wait(node_history_id):
        end_wait(node_history_id)
        AutomationWorkflowHistory.objects.filter(id=data["workflow_history"].id).update(
            started_on=timezone.now() - timedelta(hours=25)
        )

    history = run(data, on_wait)

    assert history.status == "error"
    assert history.halted
    assert "longer than 24 hours" in history.message
    assert created_rows(data) == 0


@pytest.mark.django_db
def test_the_timeout_sweep_also_ends_the_waiting_node(data_fixture):
    data = create_waiting_workflow(data_fixture)
    node_history = suspend(data)
    AutomationWorkflowHistory.objects.filter(id=data["workflow_history"].id).update(
        started_on=timezone.now() - timedelta(hours=25)
    )

    AutomationWorkflowHandler().mark_failure_for_timed_out_history()

    node_history.refresh_from_db()
    assert node_history.status == "error"
    assert node_history.workflow_history.status == "error"
    assert node_history.workflow_history.halted
    clear_local()
    assert (
        AutomationNodeHandler().resume_waiting_node(node_history.id)
        == NodeResumeDropped()
    )


@pytest.mark.django_db
def test_a_published_run_goes_on_with_its_own_version(data_fixture):
    data = create_waiting_workflow(data_fixture, publish=True)

    def on_wait(node_history_id):
        end_wait(node_history_id)
        # Changed and published again while it waits.
        AutomationNodeHandler().update_node(data["wait_node"], label="Changed")
        AutomationWorkflowHandler().publish(data["workflow"])

    history = run(data, on_wait)

    assert (history.status, history.message) == ("success", "")
    assert created_rows(data) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("state", [WorkflowState.PAUSED, WorkflowState.DISABLED])
def test_a_run_is_stopped_if_its_workflow_was_switched_off(data_fixture, state):
    data = create_waiting_workflow(data_fixture, publish=True)

    def on_wait(node_history_id):
        # Not even the end of the wait has to come.
        clear_local()
        AutomationWorkflowHandler().update_workflow(data["workflow"], state=state)

    history = run(data, on_wait)

    assert history.status == "cancelled"
    assert "paused, disabled or unpublished" in history.message
    assert history.node_histories.order_by("-id").first().status == "cancelled"
    assert created_rows(data) == 0


@pytest.mark.django_db
def test_a_run_is_stopped_if_its_workflow_was_trashed(data_fixture):
    data = create_waiting_workflow(data_fixture, publish=True)

    def on_wait(node_history_id):
        end_wait(node_history_id)
        workflow = data["workflow"]
        workspace = workflow.automation.workspace
        TrashHandler.trash(data["user"], workspace, workflow.automation, workflow)

    history = run(data, on_wait)

    assert history.status == "cancelled"
    assert "deleted" in history.message
    assert created_rows(data) == 0


@pytest.mark.django_db
def test_tasks_of_a_deleted_run_do_nothing(data_fixture):
    data = create_waiting_workflow(data_fixture)
    node_history = suspend(data)
    history_id = data["workflow_history"].id
    data["workflow_history"].delete()
    clear_local()

    assert (
        AutomationNodeHandler().resume_waiting_node(node_history.id)
        == NodeResumeDropped()
    )
    handle_workflow_dispatch_done(history_id=history_id)


@pytest.mark.django_db
def test_stopping_a_waiting_run_works_at_once(data_fixture):
    data = create_waiting_workflow(data_fixture)
    node_history = suspend(data)

    history = AutomationHistoryService().request_cancellation(
        data["user"], data["workflow_history"].id
    )

    assert history.status == "cancelled"
    node_history.refresh_from_db()
    assert node_history.status == "cancelled"
    clear_local()
    assert (
        AutomationNodeHandler().resume_waiting_node(node_history.id)
        == NodeResumeDropped()
    )


@pytest.mark.django_db
def test_a_run_goes_on_when_the_broker_lost_its_task(data_fixture):
    data = create_waiting_workflow(data_fixture)
    node_history = suspend(data)

    # A task that is a bit late isn't lost.
    end_wait(node_history.id, late=10)
    assert requeue() == []

    end_wait(node_history.id, late=300)
    [canvas] = requeue()
    # It isn't made again each minute.
    assert requeue() == []

    run_signature(canvas, on_wait=lambda node_history_id: None)

    history = data["workflow_history"]
    history.refresh_from_db()
    assert history.status == "success"
    assert created_rows(data) == 1
    # The original task was only late after all.
    run_signature(resume_waiting_node_celery_task.si(node_history.id), lambda _id: None)
    assert created_rows(data) == 1


def create_waiting_loop(data_fixture):
    """The iterator graph, with a wait between the two steps in the loop."""

    data = data_fixture.iterator_graph_fixture()
    workflow = data["workflow"]
    data["wait_node"] = add_wait_node(
        data_fixture, workflow, data["iterator_child_1_node"]
    )
    data["workflow_history"] = create_workflow_history(
        data_fixture, workflow, data["trigger_table_fields"]
    )
    clear_local()
    return data


def loop_rows(data):
    return [
        data[table].get_model().objects.count()
        for table in [
            "iterator_child_1_table",
            "iterator_child_2_table",
            "after_iteration_table",
        ]
    ]


@pytest.mark.django_db
def test_a_wait_in_a_loop(data_fixture):
    data = create_waiting_loop(data_fixture)
    iterations = []

    def on_wait(node_history_id):
        node_history = AutomationNodeHistory.objects.get(id=node_history_id)
        iterations.append(AutomationNodeHistorySerializer(node_history).data)
        end_wait(node_history_id)

    history = run(data, on_wait)

    assert (history.status, history.message) == ("success", "")
    assert [i["iteration"] for i in iterations] == [0, 1]
    assert loop_rows(data) == [2, 2, 1]


@pytest.mark.django_db
@pytest.mark.parametrize("lost_iteration", [0, 1])
def test_a_loop_goes_on_when_the_broker_lost_its_task(data_fixture, lost_iteration):
    data = create_waiting_loop(data_fixture)

    def lose_one(node_history_id):
        node_history = AutomationNodeHistory.objects.get(id=node_history_id)
        if node_history.iteration_path == str(lost_iteration):
            raise ChainDropped()
        end_wait(node_history_id)

    assert run(data, lose_one).status == "started"

    end_wait(AutomationNodeHistory.objects.get(status="waiting").id, late=300)
    [canvas] = requeue()
    run_signature(canvas)

    history = data["workflow_history"]
    history.refresh_from_db()
    assert (history.status, history.message) == ("success", "")
    # Each step ran once for each of the two items.
    assert loop_rows(data) == [2, 2, 1]


@pytest.mark.django_db
def test_waiting_runs_dont_count_as_running_for_the_rate_limit(data_fixture, settings):
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ((1, 60),)
    data = create_waiting_workflow(data_fixture)
    suspend(data)
    AutomationWorkflowHistory.objects.filter(id=data["workflow_history"].id).update(
        started_on=timezone.now() - timedelta(hours=1)
    )
    clear_local()

    handler = AutomationWorkflowHandler()
    assert handler._check_is_rate_limited(data["workflow"]) is False


@pytest.mark.django_db
def test_the_cleanup_keeps_runs_that_wait(data_fixture):
    data = create_waiting_workflow(data_fixture)
    suspend(data)
    # One item of a loop failed, another still waits.
    AutomationWorkflowHistory.objects.filter(id=data["workflow_history"].id).update(
        started_on=timezone.now() - timedelta(days=99), status="error"
    )

    AutomationWorkflowHandler().clear_old_history()

    assert AutomationWorkflowHistory.objects.count() == 1


@pytest.mark.django_db
def test_duplicate_a_wait(data_fixture):
    data = create_waiting_workflow(data_fixture, seconds="90")

    duplicate = AutomationNodeHandler().duplicate_node(data["wait_node"])

    assert duplicate.get_type().type == "wait"
    assert duplicate.service.specific.seconds["formula"] == "90"


@pytest.mark.django_db
def test_a_failed_run_that_still_waits_can_be_stopped(data_fixture):
    data = create_waiting_loop(data_fixture)
    node_history = suspend(data)
    history = data["workflow_history"]
    # An earlier step of the same item failed, but its next items still run.
    type(history).objects.filter(id=history.id).update(
        status="error", message="It failed"
    )
    user = data_fixture.create_user(workspace=data["workflow"].automation.workspace)

    history = AutomationHistoryService().request_cancellation(user, history.id)

    # It keeps its error.
    assert (history.status, history.message) == ("error", "It failed")
    assert history.halted
    node_history.refresh_from_db()
    assert (node_history.status, node_history.resume_state) == ("cancelled", None)
    # Neither the rest of this item nor the next one runs.
    clear_local()
    rest = AutomationNodeHandler().dispatch_node(
        data["iterator_child_1_node"].id, history.id, {data["iterator_node"].id: 1}
    )
    assert rest is None
    assert loop_rows(data) == [1, 0, 0]

    with pytest.raises(AutomationWorkflowHistoryNotRunning):
        AutomationHistoryService().request_cancellation(user, history.id)


@pytest.mark.django_db
def test_a_refused_wait_in_a_loop_stops_the_next_items(data_fixture):
    data = create_waiting_loop(data_fixture)
    history = data["workflow_history"]
    history.started_on = timezone.now() - timedelta(hours=23, minutes=59, seconds=30)
    history.save()

    history = run(data)

    assert (history.status, history.halted) == ("error", True)
    assert "time limit" in history.message
    # The second item never started.
    assert loop_rows(data) == [1, 0, 0]
