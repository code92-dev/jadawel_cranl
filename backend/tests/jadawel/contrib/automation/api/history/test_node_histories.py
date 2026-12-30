from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

import pytest

from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.handler import AutomationHistoryHandler
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationNodeResult,
)
from jadawel.core.trash.handler import TrashHandler
from tests.jadawel.contrib.automation.api.utils import get_api_kwargs

LIST_URL = "api:automation:workflows:history"
STEPS_URL = "api:automation:history:node_histories"
RESULT_URL = "api:automation:history:node_history_result"
CANCEL_URL = "api:automation:history:cancel_workflow_history"


def create_run(data_fixture, workflow, results, **kwargs):
    """A run in which the trigger ran once for every result."""

    now = timezone.now()
    run = data_fixture.create_automation_workflow_history(
        workflow=workflow, **{"status": "success", "completed_on": now, **kwargs}
    )
    node_histories = AutomationNodeHistory.objects.bulk_create(
        AutomationNodeHistory(
            workflow_history=run,
            node=workflow.get_trigger(),
            started_on=now + timedelta(seconds=number),
            status="success",
        )
        for number in range(len(results))
    )
    AutomationNodeResult.objects.bulk_create(
        AutomationNodeResult(node_history=node_history, result=result)
        for node_history, result in zip(node_histories, results)
    )
    clear_local()
    return run


@pytest.fixture
def setup(api_client, data_fixture):
    user, token = data_fixture.create_user_and_token()
    workflow = data_fixture.create_automation_workflow(user=user)

    def call(name, method="get", token=token, params=None, **kwargs):
        url = reverse(name, kwargs=kwargs)
        return getattr(api_client, method)(url, params, **get_api_kwargs(token))

    return user, workflow, call


@pytest.mark.django_db
def test_the_list_of_runs_without_their_steps(data_fixture, setup):
    _, workflow, call = setup
    run = create_run(data_fixture, workflow, [{"text": "SECRET"}] * 3)
    failed = create_run(data_fixture, workflow, [{}], status="error")
    failed.node_histories.update(status="waiting")

    with CaptureQueriesContext(connection) as queries:
        response = call(
            LIST_URL, workflow_id=workflow.id, params={"node_histories": "false"}
        )

    assert response.status_code == 200
    assert (response.json()["success_count"], response.json()["fail_count"]) == (1, 1)
    second, first = response.json()["results"]
    assert (first["id"], first["node_history_count"], first["is_waiting"]) == (
        run.id,
        3,
        False,
    )
    assert (second["id"], second["node_history_count"], second["is_waiting"]) == (
        failed.id,
        1,
        True,
    )
    assert "node_histories" not in first and "event_payload" not in first
    assert not [q for q in queries if "noderesult" in q["sql"]]


@pytest.mark.django_db
def test_the_list_a_client_of_the_released_version_gets_is_limited(
    data_fixture, setup, monkeypatch
):
    _, workflow, call = setup
    monkeypatch.setattr(AutomationHistoryHandler, "MAX_LISTED_NODE_HISTORIES", 3)
    small = {"text": "small"}
    big = {
        "edge": {"label": "Yes"},
        "went_back": True,
        "text": "".join(chr(33 + (i * i) % 90) for i in range(200_000)),
    }
    old_run = create_run(data_fixture, workflow, [small])
    run = create_run(data_fixture, workflow, [small, big, small, small])

    def listed():
        clear_local()
        response = call(LIST_URL, workflow_id=workflow.id)
        assert response.status_code == 200
        results = response.json()["results"]
        assert [result["id"] for result in results] == [run.id, old_run.id]
        return [
            [entry["result"] for entry in result["node_histories"]]
            for result in results
        ]

    # The last step of the run isn't there, everything else is.
    assert listed() == [[small, big, small], [small]]

    monkeypatch.setattr(AutomationHistoryHandler, "MAX_LISTED_RESULTS_SIZE", 1000)
    [[first, left_out, third], [other]] = listed()
    assert first == third == other == small
    # What the page shows of it is still there.
    assert left_out.pop("_omitted").startswith("This result is too large")
    assert left_out == {"edge": {"label": "Yes"}, "went_back": True}


@pytest.mark.django_db
def test_the_steps_of_a_run_come_in_pages(data_fixture, setup):
    _, workflow, call = setup
    results = [{"text": f"SECRET {number}", "edge": None} for number in range(5)]
    results[1] = {"edge": {"label": "Yes", "uid": "x"}}
    results[2] = {"went_back": True, "text": "SECRET"}
    results[3] = [1, 2]
    run = create_run(data_fixture, workflow, results)
    create_run(data_fixture, workflow, [{}])

    pages = [
        call(
            STEPS_URL, workflow_history_id=run.id, params={"size": 2, "page": number}
        ).json()
        for number in [1, 2, 3]
    ]

    assert [page["count"] for page in pages] == [5] * 3
    assert [len(page["results"]) for page in pages] == [2, 2, 1]
    entries = [entry for page in pages for entry in page["results"]]
    assert [entry["id"] for entry in entries] == list(
        run.node_histories.order_by("id").values_list("id", flat=True)
    )
    assert [entry["result"] for entry in entries] == [
        {},
        {"edge": {"label": "Yes", "uid": "x"}},
        {"went_back": True},
        {},
        {},
    ]
    assert entries[0]["iteration"] == 0
    assert entries[0]["node_type"] == workflow.get_trigger().get_type().type
    assert "SECRET" not in str(pages)

    response = call(STEPS_URL, workflow_history_id=run.id, params={"size": 101})
    assert response.json()["error"] == "ERROR_PAGE_SIZE_LIMIT"


@pytest.mark.django_db
def test_a_page_of_steps_takes_the_same_number_of_queries(data_fixture, setup):
    _, workflow, call = setup
    counts = []
    # The first request also fills caches.
    for number in [2, 2, 20]:
        run = create_run(data_fixture, workflow, [{"a": 1}] * number)
        with CaptureQueriesContext(connection) as queries:
            assert call(STEPS_URL, workflow_history_id=run.id).status_code == 200
        counts.append(len(queries))
    assert counts[1] == counts[2]


@pytest.mark.django_db
def test_the_result_of_one_step(data_fixture, setup):
    _, workflow, call = setup
    run = create_run(data_fixture, workflow, [{"text": "one"}, {"text": "two"}])
    _, second = run.node_histories.order_by("id")

    response = call(RESULT_URL, node_history_id=second.id)
    assert (response.status_code, response.json()) == (200, {"result": {"text": "two"}})

    second.node_results.all().delete()
    assert call(RESULT_URL, node_history_id=second.id).json() == {"result": {}}


@pytest.mark.django_db
def test_who_may_see_the_steps(data_fixture, setup):
    user, workflow, call = setup
    run = create_run(data_fixture, workflow, [{}])
    node_history = run.node_histories.get()
    _, other_token = data_fixture.create_user_and_token()

    def statuses(run_id=run.id, node_history_id=node_history.id, **kwargs):
        clear_local()
        return [
            call(STEPS_URL, workflow_history_id=run_id, **kwargs).status_code,
            call(RESULT_URL, node_history_id=node_history_id, **kwargs).status_code,
        ]

    assert statuses() == [200, 200]
    assert statuses(token=other_token) == [401, 401]
    assert statuses(run_id=0, node_history_id=0) == [404, 404]

    # The run of a simulation isn't in the history.
    run.simulate_until_node = workflow.get_trigger()
    run.save()
    assert statuses() == [404, 404]
    run.simulate_until_node = None
    run.save()
    assert statuses() == [200, 200]

    automation = workflow.automation
    TrashHandler.trash(user, automation.workspace, automation, workflow)
    assert statuses() == [404, 404]


@pytest.mark.django_db
def test_stopping_a_run_does_not_load_all_of_its_steps(
    data_fixture, setup, monkeypatch
):
    _, workflow, call = setup
    monkeypatch.setattr(AutomationHistoryHandler, "MAX_LISTED_NODE_HISTORIES", 3)
    run = create_run(
        data_fixture, workflow, [{"a": 1}] * 5, status="started", completed_on=None
    )

    response = call(CANCEL_URL, method="post", workflow_history_id=run.id)

    assert response.status_code == 200
    assert [entry["result"] for entry in response.json()["node_histories"]] == [
        {"a": 1}
    ] * 3
