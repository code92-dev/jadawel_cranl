from unittest.mock import patch

from django.db import connection

import pytest

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.constants import HistoryStatusChoices
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationNodeResult,
)
from jadawel.contrib.automation.nodes.constants import (
    AUTOMATION_NODE_MAX_RETRIES,
    AUTOMATION_NODE_RETRY_COUNTDOWNS,
)
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.registries import automation_node_type_registry
from jadawel.contrib.automation.nodes.tasks import dispatch_node_celery_task
from jadawel.contrib.automation.nodes.types import (
    NodeDispatchDropped,
    NodeDispatchRetry,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.core.services.exceptions import (
    RemoteBusyDispatchException,
    RuntimeDispatchException,
    ServiceImproperlyConfiguredDispatchException,
    UnexpectedDispatchException,
)
from jadawel.core.services.types import DispatchResult
from tests.jadawel.contrib.automation.nodes.test_node_dispatch_async import (
    create_workflow,
)
from tests.jadawel.contrib.automation.nodes.test_wait_node import (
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

HTTP_DISPATCH = (
    "jadawel.contrib.automation.nodes.node_types.CoreHttpRequestNodeType.dispatch"
)
BUSY = RuntimeDispatchException("Connection reset")


def answer(status_code):
    return DispatchResult(data={"status_code": status_code, "body": {}})


def create_retrying_workflow(data_fixture, **policy):
    """Trigger, HTTP request that is retried twice by default, create row."""

    data = create_workflow(data_fixture)
    data["http_node"] = data_fixture.create_automation_node(
        type="http_request",
        workflow=data["workflow"],
        reference_node=data["trigger_node"],
        position="south",
        output="",
        **{"on_failure": "retry", "max_retries": 2, **policy},
    )
    return data


def run(data):
    return run_workflow(data["workflow"], data["workflow_history"])


def tries(data):
    return list(
        AutomationNodeHistory.objects.filter(node_id=data["http_node"].id)
        .order_by("attempt")
        .values_list("attempt", "status")
    )


def test_there_is_a_delay_for_every_retry():
    assert len(AUTOMATION_NODE_RETRY_COUNTDOWNS) == AUTOMATION_NODE_MAX_RETRIES


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_run_continues_after_a_retry_that_succeeds(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = [BUSY, BUSY, answer(200)]
    data = create_retrying_workflow(data_fixture)

    history = run(data)

    assert history.status == HistoryStatusChoices.SUCCESS
    assert history.message == ""
    assert tries(data) == [(1, "retried"), (2, "retried"), (3, "success")]
    # The steps around the retried one ran only once.
    for node in ["trigger_node", "action_node"]:
        assert AutomationNodeHistory.objects.filter(node_id=data[node].id).count() == 1
    assert data["action_table"].get_model().objects.count() == 1


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_run_fails_when_all_the_retries_failed(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = BUSY
    data = create_retrying_workflow(data_fixture)

    history = run(data)

    assert mock_dispatch.call_count == 3
    assert history.status == HistoryStatusChoices.ERROR
    assert history.message.startswith("Failed after 3 attempts.")
    details = history.message_details
    assert (details["code"], details["values"]["count"]) == ("failed_after_attempts", 3)
    assert details["values"]["error"]["code"] == "step_failed"
    assert "Connection reset" in history.message
    assert tries(data) == [(1, "retried"), (2, "retried"), (3, "error")]
    assert data["action_table"].get_model().objects.count() == 0


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_a_retry_waits_and_says_so_in_the_history(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = BUSY
    data = create_retrying_workflow(data_fixture)
    ids = data["http_node"].id, data["workflow_history"].id
    AutomationNodeHandler().dispatch_node(*ids)

    result = AutomationNodeHandler().dispatch_node(*ids, attempt=2)

    assert result == NodeDispatchRetry(next_attempt=3, countdown=5)
    node_history = AutomationNodeHistory.objects.get(
        node_id=data["http_node"].id, attempt=2
    )
    assert node_history.status == HistoryStatusChoices.RETRIED
    assert node_history.completed_on is not None
    assert "Connection reset" in node_history.message
    assert node_history.message.endswith("Retry 2 of 2 follows in 5 seconds.")
    values = node_history.message_details["values"]
    assert (values["attempt"], values["max"], values["count"]) == (2, 2, 5)
    data["workflow_history"].refresh_from_db()
    assert data["workflow_history"].status == HistoryStatusChoices.STARTED


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error,policy,retried",
    [
        (BUSY, {}, True),
        (RemoteBusyDispatchException("Too many requests"), {}, True),
        (BUSY, {"on_failure": "stop"}, False),
        (UnexpectedDispatchException("Something else"), {}, False),
        (ServiceImproperlyConfiguredDispatchException("No URL"), {}, False),
        (ValueError("A bug"), {}, False),
    ],
)
@patch(HTTP_DISPATCH)
def test_only_passing_failures_are_retried(
    mock_dispatch, data_fixture, error, policy, retried
):
    mock_dispatch.side_effect = error
    data = create_retrying_workflow(data_fixture, **policy)

    result = AutomationNodeHandler().dispatch_node(
        data["http_node"].id, data["workflow_history"].id
    )

    assert isinstance(result, NodeDispatchRetry) is retried
    data["workflow_history"].refresh_from_db()
    assert data["workflow_history"].status == ("started" if retried else "error")


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_a_simulation_is_not_retried_but_a_test_run_is(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = BUSY
    data = create_retrying_workflow(data_fixture)
    history = data["workflow_history"]
    handler = AutomationNodeHandler()

    history.is_test_run = True
    history.save()
    assert handler.dispatch_node(data["http_node"].id, history.id) is not None

    history.simulate_until_node = data["http_node"]
    history.save()
    assert handler.dispatch_node(data["http_node"].id, history.id) is None


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_retry_condition_decides_from_the_result(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = [answer(503), answer(200)]
    data = create_retrying_workflow(
        data_fixture, retry_condition="get('current_node.status_code') >= 500"
    )

    history = run(data)

    assert history.status == HistoryStatusChoices.SUCCESS
    assert tries(data) == [(1, "retried"), (2, "success")]
    results = AutomationNodeResult.objects.filter(
        node_history__node_id=data["http_node"].id
    ).order_by("id")
    # What every try returned is kept, and the next steps read the last one.
    assert [r.result["status_code"] for r in results] == [503, 200]
    result = AutomationHistoryHandler().get_node_result(history, data["http_node"], "")
    assert result["status_code"] == 200


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_invalid_retry_condition_fails_the_run(mock_dispatch, data_fixture):
    mock_dispatch.return_value = answer(200)
    data = create_retrying_workflow(
        data_fixture, retry_condition="get('previous_node.0.a')"
    )

    result = AutomationNodeHandler().dispatch_node(
        data["http_node"].id, data["workflow_history"].id
    )

    assert result is None
    data["workflow_history"].refresh_from_db()
    assert data["workflow_history"].status == HistoryStatusChoices.ERROR
    assert "The retry condition is invalid." in data["workflow_history"].message


@pytest.mark.django_db
def test_a_failed_dispatch_leaves_no_changes_behind(data_fixture):
    """A database error must neither break the run nor keep half of the work."""

    data = create_workflow(data_fixture)
    model = data["action_table"].get_model()

    def create_then_break(*args, **kwargs):
        model.objects.create()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1/0")

    service_type = data["action_node"].service.get_type()
    with patch.object(type(service_type), "dispatch_data", create_then_break):
        AutomationNodeHandler().dispatch_node(
            data["trigger_node"].id, data["workflow_history"].id
        )
        clear_local()
        AutomationNodeHandler().dispatch_node(
            data["action_node"].id, data["workflow_history"].id
        )

    data["workflow_history"].refresh_from_db()
    assert data["workflow_history"].status == HistoryStatusChoices.ERROR
    assert "division by zero" in data["workflow_history"].message
    assert model.objects.count() == 0


def test_the_task_schedules_the_next_attempt_after_the_transaction():
    retry_error = RuntimeError("retry requested")
    with (
        patch.object(
            AutomationNodeHandler,
            "dispatch_node",
            return_value=NodeDispatchRetry(next_attempt=2, countdown=2),
        ),
        patch("jadawel.core.db.transaction.atomic"),
        patch.object(
            dispatch_node_celery_task, "retry", side_effect=retry_error
        ) as retry,
        pytest.raises(RuntimeError),
    ):
        dispatch_node_celery_task.run(1, 2)

    retry.assert_called_once_with(countdown=2, kwargs={"attempt": 2})
    assert dispatch_node_celery_task.max_retries is None


@pytest.mark.django_db
def test_node_types_that_would_fail_again_have_no_error_policy(data_fixture):
    without = {"router", "iterator", "response"}
    for node_type in automation_node_type_registry.get_all():
        expected = node_type.is_workflow_action and node_type.type not in without
        assert node_type.has_error_policy is expected or node_type.type not in (
            without | {"http_request", "smtp_email", "ai_agent"}
        )
        assert ("on_failure" in node_type.allowed_fields) is node_type.has_error_policy

    node = data_fixture.create_automation_node(type="router")
    AutomationNodeHandler().update_node(node, on_failure="retry")
    node.refresh_from_db()
    assert node.on_failure == "stop"


@pytest.mark.django_db
def test_error_policy_is_kept_when_duplicating_and_importing(data_fixture):
    data = create_workflow(data_fixture)
    field = data["action_table"].field_set.first()
    condition = f"get('current_node.{field.db_column}') = 'x'"
    node = data["action_node"]
    AutomationNodeHandler().update_node(
        node, on_failure="retry", max_retries=4, retry_condition=condition
    )

    duplicated = AutomationNodeHandler().duplicate_node(node)
    assert (duplicated.on_failure, duplicated.max_retries) == ("retry", 4)
    assert duplicated.retry_condition["formula"] == condition

    exported = AutomationNodeHandler().export_node(node)
    other_field = data_fixture.create_text_field(table=data["action_table"])
    integration_id = node.service.integration_id
    id_mapping = {
        "integrations": {integration_id: integration_id},
        "database_tables": {data["action_table"].id: data["action_table"].id},
        "database_fields": {field.id: other_field.id},
    }
    imported = AutomationNodeHandler().import_node(
        data["workflow"], exported, id_mapping
    )
    assert other_field.db_column in imported.retry_condition["formula"]

    # An export of an older version has no error policy.
    for key in ["on_failure", "max_retries", "retry_condition"]:
        del exported[key]
    imported = AutomationNodeHandler().import_node(
        data["workflow"], exported, id_mapping
    )
    assert (imported.on_failure, imported.max_retries) == ("stop", 2)

    exported.update(on_failure="nope", max_retries=99)
    imported = AutomationNodeHandler().import_node(
        data["workflow"], exported, id_mapping
    )
    assert (imported.on_failure, imported.max_retries) == ("stop", 5)


@pytest.mark.django_db
def test_error_policy_is_published(data_fixture):
    data = create_retrying_workflow(data_fixture, max_retries=3)

    published = AutomationWorkflowHandler().publish(data["workflow"])

    http_node = published.automation_workflow_nodes.get(
        content_type__model="corehttprequestactionnode"
    )
    assert (http_node.on_failure, http_node.max_retries) == ("retry", 3)


def lose_task(retry):
    raise ChainDropped()


@pytest.mark.django_db
@patch(HTTP_DISPATCH)
def test_a_retry_the_broker_lost_is_made_after_all(mock_dispatch, data_fixture):
    mock_dispatch.side_effect = [BUSY, BUSY, answer(200)]
    data = create_retrying_workflow(data_fixture)
    history = data["workflow_history"]
    run_workflow(data["workflow"], history, on_retry=lose_task)
    assert history.status == HistoryStatusChoices.STARTED
    lost = AutomationNodeHistory.objects.get(node_id=data["http_node"].id)

    # A busy queue can delay it for a few minutes.
    end_wait(lost.id, late=200)
    assert requeue() == []

    end_wait(lost.id, late=400)
    [canvas] = requeue()
    assert requeue() == []
    run_signature(canvas)

    history.refresh_from_db()
    assert (history.status, history.message) == (HistoryStatusChoices.SUCCESS, "")
    assert tries(data) == [(1, "retried"), (2, "retried"), (3, "success")]
    assert data["action_table"].get_model().objects.count() == 1
    # There is nothing left to go on with.
    AutomationNodeHistory.objects.update(resume_at="2020-01-01T00:00:00Z")
    assert requeue() == []

    # The original task was only late after all.
    clear_local()
    late = AutomationNodeHandler().dispatch_node(
        data["http_node"].id, history.id, attempt=2
    )
    assert late == NodeDispatchDropped()
    assert mock_dispatch.call_count == 3


@pytest.mark.django_db
@pytest.mark.parametrize("lost_item", [0, 1])
@patch(HTTP_DISPATCH)
def test_a_loop_goes_on_when_the_broker_lost_a_retry(
    mock_dispatch, data_fixture, lost_item
):
    answers = [answer(200), answer(200)]
    answers.insert(lost_item, BUSY)
    mock_dispatch.side_effect = answers
    data = create_waiting_loop(data_fixture)
    data_fixture.create_automation_node(
        type="http_request",
        workflow=data["workflow"],
        reference_node=data["iterator_child_1_node"],
        position="south",
        output="",
        on_failure="retry",
        max_retries=1,
    )
    history = data["workflow_history"]
    run_workflow(data["workflow"], history, on_retry=lose_task)
    assert history.status == HistoryStatusChoices.STARTED

    lost = AutomationNodeHistory.objects.get(status="retried")
    end_wait(lost.id, late=400)
    [canvas] = requeue()
    run_signature(canvas)

    history.refresh_from_db()
    assert (history.status, history.message) == (HistoryStatusChoices.SUCCESS, "")
    assert loop_rows(data) == [2, 2, 1]


@pytest.mark.django_db
@pytest.mark.parametrize("changes", [{"halted": True}, {"status": "cancelled"}])
@patch(HTTP_DISPATCH, side_effect=BUSY)
def test_a_run_that_ended_has_no_retries(_mock, data_fixture, changes):
    data = create_retrying_workflow(data_fixture)
    history = data["workflow_history"]
    run_workflow(data["workflow"], history, on_retry=lose_task)
    lost = AutomationNodeHistory.objects.get(node_id=data["http_node"].id)
    end_wait(lost.id, late=400)
    type(history).objects.filter(id=history.id).update(**changes)

    assert requeue() == []
