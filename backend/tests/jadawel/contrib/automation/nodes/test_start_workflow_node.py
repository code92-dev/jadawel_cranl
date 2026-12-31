from io import BytesIO

from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

import pytest
from rest_framework.exceptions import ValidationError

from jadawel.config.celery import clear_local
from jadawel.config.settings import base as base_settings
from jadawel.contrib.automation.history.models import AutomationWorkflowHistory
from jadawel.contrib.automation.nodes.actions import UpdateAutomationNodeActionType
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.service import AutomationNodeService
from jadawel.contrib.automation.workflows.chain import chain_depth
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.integrations.core.models import CoreStartWorkflowService
from jadawel.core.action.handler import ActionHandler
from jadawel.core.cache import global_cache
from jadawel.core.handler import CoreHandler
from jadawel.core.notifications.models import Notification
from jadawel.core.registries import ImportExportConfig
from jadawel.core.trash.handler import TrashHandler
from tests.jadawel.contrib.automation.nodes.test_wait_node import add_wait_node
from tests.jadawel.contrib.automation.run_utils import run_signature, run_workflow


def add_start_node(data_fixture, workflow, target=None, payload=""):
    node = data_fixture.create_automation_node(type="start_workflow", workflow=workflow)
    service = node.service.specific
    service.workflow = target
    service.payload = payload
    service.save()
    clear_local()
    return AutomationNodeHandler().get_node(node.id)


def create_starting_workflow(
    data_fixture, target_trigger="http_trigger", payload='\'{"name": "Sara"}\''
):
    """
    A workflow that starts another one, which is published and in another automation of
    the same workspace. The other one makes a row.
    """

    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    source, target = [
        data_fixture.create_automation_workflow(
            user,
            automation=data_fixture.create_automation_application(
                user=user, workspace=workspace
            ),
            trigger_type=trigger_type,
            name=name,
        )
        for name, trigger_type in [("Source", "periodic"), ("Target", target_trigger)]
    ]
    table = data_fixture.create_database_table(
        database=data_fixture.create_database_application(workspace=workspace)
    )
    field = data_fixture.create_text_field(table=table)
    data = {
        "user": user,
        "workspace": workspace,
        "source": source,
        "target": target,
        "table": table,
        "field": field,
    }
    add_create_row_node(data_fixture, data, target)
    data["published"] = publish(target)
    data["start_node"] = add_start_node(data_fixture, source, target, payload)
    return data


def add_create_row_node(data_fixture, data, workflow):
    service = data_fixture.create_local_jadawel_upsert_row_service(
        table=data["table"],
        integration=data_fixture.create_local_jadawel_integration(
            user=data["user"], application=workflow.automation
        ),
    )
    service.field_mappings.create(
        field=data["field"],
        value=f"get('previous_node.{workflow.get_trigger().id}.body.name')",
    )
    return data_fixture.create_local_jadawel_create_row_action_node(
        workflow=workflow, service=service
    )


def publish(workflow):
    clear_local()
    with transaction.atomic():
        published = AutomationWorkflowHandler().publish(workflow)
    clear_local()
    return published


def run_source(data_fixture, data, **kwargs):
    """Runs the workflow that starts the other one, and returns its history."""

    clear_local()
    history = data_fixture.create_automation_workflow_history(
        workflow=data["source"], event_payload=None
    )
    return run_workflow(data["source"], history, **kwargs)


def target_runs(data):
    return AutomationWorkflowHistory.objects.filter(
        original_workflow=data["target"]
    ).order_by("id")


def set_target(data, target):
    service = data["start_node"].service.specific
    service.workflow = target
    service.save()
    clear_local()


def target_of(node):
    clear_local()
    return AutomationNodeHandler().get_node(node.id).service.specific.workflow_id


def start_node_of(workflow):
    clear_local()
    [node] = [
        node
        for node in AutomationNodeHandler().get_nodes(workflow)
        if node.get_type().type == "start_workflow"
    ]
    return node


@pytest.mark.django_db
@pytest.mark.parametrize("payload", ['\'{"name": "Sara"}\'', "'Just a text'"])
def test_starts_another_workflow_with_data(data_fixture, payload):
    data = create_starting_workflow(data_fixture, payload=payload)

    history = run_source(data_fixture, data)

    assert (history.status, history.message) == ("success", "")
    [run] = target_runs(data)
    assert (run.status, run.workflow_id) == ("started", data["published"].id)
    assert (history.chain_depth, run.chain_depth) == (0, 1)
    text = payload.strip("'")
    is_json = text.startswith("{")
    assert run.event_payload["raw_body"] == text
    assert run.event_payload["body"] == ({"name": "Sara"} if is_json else text)
    result = history.node_histories.get(node=data["start_node"]).node_results.get()
    assert result.result == {"run_id": run.id}

    if is_json:
        assert run_workflow(run.workflow, run).status == "success"
        [row] = data["table"].get_model().objects.all()
        assert getattr(row, data["field"].db_column) == "Sara"


@pytest.mark.django_db
def test_starts_a_scheduled_workflow(data_fixture):
    data = create_starting_workflow(data_fixture, target_trigger="periodic")

    assert run_source(data_fixture, data).status == "success"
    [run] = target_runs(data)
    assert run.event_payload is None


def set_state(state):
    def change(data_fixture, data):
        data["published"].state = state
        data["published"].save()

    return change


def move_to_other_workspace(data_fixture, data):
    automation = data["target"].automation
    automation.workspace = data_fixture.create_workspace(user=data["user"])
    automation.save()


REFUSED = {
    "paused": (set_state(WorkflowState.PAUSED), "is not published"),
    "disabled": (set_state(WorkflowState.DISABLED), "is not published"),
    "never published": (
        lambda data_fixture, data: data["published"].automation.delete(),
        "is not published",
    ),
    "in the trash": (
        lambda data_fixture, data: TrashHandler.trash(
            data["user"],
            data["workspace"],
            data["target"].automation,
            data["target"],
        ),
        "or it was deleted",
    ),
    "automation in the trash": (
        lambda data_fixture, data: CoreHandler().delete_application(
            data["user"], data["target"].automation.application_ptr
        ),
        "or it was deleted",
    ),
    "deleted for good": (
        lambda data_fixture, data: data["target"].delete(),
        "or it was deleted",
    ),
    "in another workspace": (move_to_other_workspace, "or it was deleted"),
}


@pytest.mark.django_db
@pytest.mark.parametrize("name", list(REFUSED))
def test_a_workflow_that_cannot_be_started(data_fixture, name):
    data = create_starting_workflow(data_fixture)
    change, error = REFUSED[name]
    change(data_fixture, data)

    history = run_source(data_fixture, data)

    assert history.status == "error"
    assert error in history.message
    assert AutomationWorkflowHistory.objects.count() == 1


@pytest.mark.django_db
def test_a_workflow_with_another_trigger_cannot_be_started(data_fixture):
    data = create_starting_workflow(
        data_fixture, target_trigger="local_jadawel_rows_created"
    )

    history = run_source(data_fixture, data)

    assert "can only be started by its own event" in history.message
    assert not target_runs(data).exists()


@pytest.mark.django_db
def test_only_a_workflow_the_user_may_run_can_be_chosen(data_fixture):
    data = create_starting_workflow(data_fixture)
    user, node = data["user"], data["start_node"]
    other_workspace = data_fixture.create_automation_workflow(user)
    set_target(data, None)

    def choose(user, workflow_id):
        clear_local()
        AutomationNodeService().update_node(
            user, node.id, service={"workflow_id": workflow_id}
        )
        return target_of(node)

    for workflow_id in [other_workspace.id, data["published"].id, 999999]:
        with pytest.raises(ValidationError, match="does not exist"):
            choose(user, workflow_id)
        with pytest.raises(ValidationError, match="does not exist"):
            clear_local()
            AutomationNodeService().create_node(
                user,
                node.get_type(),
                data["source"],
                node.id,
                service={"workflow_id": workflow_id},
            )
    assert target_of(node) is None
    assert choose(user, data["target"].id) == data["target"].id

    from jadawel.contrib.automation.workflows.start import can_start_workflow

    assert can_start_workflow(user, data["target"].id)
    assert not can_start_workflow(data_fixture.create_user(), data["target"].id)


@pytest.mark.django_db
def test_tries_again_when_the_other_workflow_ran_too_often(data_fixture, settings):
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ((1, 60),)
    data = create_starting_workflow(data_fixture)
    assert run_source(data_fixture, data).status == "success"

    history = run_source(data_fixture, data)
    assert history.status == "error"
    assert "can't be started right now" in history.message
    refusal = history.message_details["values"]["error"]
    assert refusal["code"] == "start_refused_now"
    assert refusal["values"]["reason"]["code"] == "rate_limited"

    node = data["start_node"]
    # A condition would start a second run, so it isn't used.
    node.retry_condition = "true"
    node.on_failure, node.max_retries = "retry", 2
    node.save()
    retries = []

    def on_retry(retry):
        retries.append(retry.next_attempt)
        target_runs(data).delete()

    history = run_source(data_fixture, data, on_retry=on_retry)

    assert (history.status, retries) == ("success", [2])
    assert target_runs(data).count() == 1


@pytest.mark.django_db
def test_the_retry_condition_cannot_be_set(data_fixture):
    data = create_starting_workflow(data_fixture)

    AutomationNodeService().update_node(
        data["user"],
        data["start_node"].id,
        on_failure="retry",
        retry_condition={"formula": "true", "mode": "advanced"},
    )

    clear_local()
    node = AutomationNodeHandler().get_node(data["start_node"].id)
    assert node.on_failure == "retry"
    assert not node.retry_condition["formula"]


@pytest.mark.django_db
def test_a_workflow_that_starts_itself_stops(
    data_fixture, settings, django_capture_on_commit_callbacks
):
    settings.AUTOMATION_MAX_CHAIN_LENGTH = 3
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ()
    data = create_starting_workflow(data_fixture)
    target = data["target"]
    add_start_node(data_fixture, target, target)
    publish(target)

    with django_capture_on_commit_callbacks(execute=True):
        history = run_source(data_fixture, data)

    assert history.status == "success"
    runs = list(target_runs(data))
    assert [run.chain_depth for run in runs] == [1, 2]
    assert [run.status for run in runs] == ["success", "error"]
    assert runs[-1].message == (
        "The run was not started because workflows can start each other in a chain of "
        "3 runs at most."
    )
    assert runs[-1].halted


@pytest.mark.django_db
def test_a_workflow_that_triggers_itself_with_a_row_stops(
    data_fixture, settings, django_capture_on_commit_callbacks
):
    settings.AUTOMATION_MAX_CHAIN_LENGTH = 3
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ()
    data = create_starting_workflow(
        data_fixture, target_trigger="local_jadawel_rows_created"
    )
    for workflow in [data["target"], data["published"]]:
        service = workflow.get_trigger().service.specific
        service.table = data["table"]
        service.save()
    clear_local()

    def create_row():
        last_run = target_runs(data).last()
        with django_capture_on_commit_callbacks(execute=True):
            RowHandler().create_row(data["user"], data["table"], {})
        runs = target_runs(data).filter(id__gt=last_run.id if last_run else 0)
        return [(run.chain_depth, run.status) for run in runs]

    succeeded = [(0, "success"), (1, "success"), (2, "success")]
    assert create_row() == succeeded + [(3, "error")]
    assert "chain of 3 runs at most" in target_runs(data).last().message
    # The next one that isn't started by a workflow starts a new chain. The refusals are
    # only in the history once in a while, just like those of a rate limit.
    assert create_row() == succeeded
    assert data["table"].get_model().objects.count() == 8
    target = AutomationWorkflowHandler()._get_chain_refusal_cache_key(data["target"])
    global_cache.invalidate(target)
    assert create_row() == succeeded + [(3, "error")]


@pytest.mark.django_db
def test_refusals_at_the_chain_limit_do_not_count_as_runs(data_fixture, settings):
    settings.AUTOMATION_MAX_CHAIN_LENGTH = 3
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ((2, 60),)
    settings.AUTOMATION_WORKFLOW_ERROR_LIMITS = ((2, 60),)
    settings.AUTOMATION_WORKFLOW_MAX_CONSECUTIVE_ERRORS = 2
    data = create_starting_workflow(data_fixture)
    handler, published = AutomationWorkflowHandler(), data["published"]

    for _ in range(4):
        global_cache.invalidate(handler._get_chain_refusal_cache_key(data["target"]))
        with chain_depth(3):
            assert handler.async_start_workflow(published).status == "error"

    # One that failed at an allowed depth does count.
    with chain_depth(2):
        history = handler.async_start_workflow(published)
    assert history.status == "started"
    AutomationWorkflowHistory.objects.filter(id=history.id).update(status="error")
    assert handler.async_start_workflow(published).status == "started"
    history = handler.async_start_workflow(published)
    assert "rate limited" in history.message
    published.refresh_from_db()
    assert published.state == "live"


@pytest.mark.django_db
@pytest.mark.parametrize("on_failure", ["stop", "retry"])
def test_a_workflow_with_too_many_errors_is_really_disabled(
    data_fixture, settings, on_failure, django_capture_on_commit_callbacks
):
    settings.AUTOMATION_WORKFLOW_MAX_CONSECUTIVE_ERRORS = 1
    data = create_starting_workflow(data_fixture)
    data["target"].notification_recipients.set([data["user"]])
    data["start_node"].on_failure = on_failure
    data["start_node"].save()
    now = timezone.now()
    for _ in range(2):
        data_fixture.create_automation_workflow_history(
            original_workflow=data["target"],
            workflow=data["published"],
            status="error",
            started_on=now,
            completed_on=now,
        )

    with django_capture_on_commit_callbacks(execute=True), transaction.atomic():
        history = run_source(data_fixture, data)

    assert history.status == "error"
    assert "was disabled due to too many consecutive errors" in history.message
    run = target_runs(data).last()
    assert (run.status, run.chain_depth) == ("disabled", 1)
    assert run.message in history.message
    for workflow in [data["published"], data["target"]]:
        workflow.refresh_from_db()
        assert workflow.state == "disabled"
    assert Notification.objects.filter(type="automation_workflow_disabled").exists()


@pytest.mark.django_db
def test_a_refusal_for_running_too_often_is_in_the_history_of_the_other_workflow(
    data_fixture, settings
):
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ((1, 60),)
    data = create_starting_workflow(data_fixture)
    assert run_source(data_fixture, data).status == "success"

    with transaction.atomic():
        history = run_source(data_fixture, data)
        # The second refusal isn't added to the history, so its reason isn't known.
        second = run_source(data_fixture, data)

    assert [run.status for run in target_runs(data)] == ["started", "error"]
    assert target_runs(data).last().message in history.message
    assert "It ran too often" in second.message


@pytest.mark.django_db
def test_the_sample_data_of_the_step_says_why_it_failed(data_fixture, settings):
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ((1, 60),)
    data = create_starting_workflow(data_fixture)
    run_source(data_fixture, data)

    clear_local()
    history = data_fixture.create_automation_workflow_history(
        workflow=data["source"],
        event_payload=None,
        simulate_until_node=data["start_node"],
    )
    # The history of a simulation is deleted at its end.
    run_signature(AutomationWorkflowHandler().start_workflow(data["source"], history))

    service = CoreStartWorkflowService.objects.get(id=data["start_node"].service_id)
    assert "can't be started right now" in service.sample_data["_error"]


def test_the_default_length_of_a_chain():
    assert base_settings.AUTOMATION_MAX_CHAIN_LENGTH == 30


@pytest.mark.django_db
def test_the_length_of_the_chain_survives_a_wait(data_fixture, settings):
    settings.AUTOMATION_MAX_CHAIN_LENGTH = 3
    data = create_starting_workflow(data_fixture)
    source = data["source"]
    AutomationNodeService().delete_node(data["user"], data["start_node"].id)
    clear_local()
    source.refresh_from_db()
    add_wait_node(data_fixture, source, source.get_trigger())
    add_start_node(data_fixture, source, data["target"])

    for depth, status in [(1, "success"), (2, "error")]:
        clear_local()
        history = data_fixture.create_automation_workflow_history(
            workflow=source, event_payload=None, chain_depth=depth
        )
        assert run_workflow(source, history).status == status
    assert target_runs(data).count() == 1


@pytest.mark.django_db
def test_copies_start_the_right_workflow(data_fixture):
    data = create_starting_workflow(data_fixture)
    source, target, user = data["source"], data["target"], data["user"]
    handler = AutomationWorkflowHandler()

    copy = handler.duplicate_workflow(source)
    assert start_node_of(copy).service.specific.workflow_id == target.id
    assert start_node_of(publish(source)).service.specific.workflow_id == target.id
    clear_local()
    node_copy = AutomationNodeService().duplicate_node(user, data["start_node"].id)
    assert target_of(node_copy) == target.id
    clear_local()
    AutomationNodeService().delete_node(user, node_copy.id)

    # A workflow that starts itself.
    set_target(data, source)
    clear_local()
    copy = handler.duplicate_workflow(source)
    assert start_node_of(copy).service.specific.workflow_id == copy.id
    assert start_node_of(publish(source)).service.specific.workflow_id == source.id

    # Together with the automation it's in.
    set_target(data, target)
    copy = CoreHandler().duplicate_application(user, source.automation).specific
    copied = copy.workflows.get(name="Source")
    assert start_node_of(copied).service.specific.workflow_id == target.id


@pytest.mark.django_db(transaction=True)
def test_an_import_starts_the_imported_workflow_or_none(data_fixture):
    data = create_starting_workflow(data_fixture)
    user = data["user"]
    other_workspace = data_fixture.create_workspace(user=user)

    def import_into(workspace, applications, **config):
        config = ImportExportConfig(include_permission_data=False, **config)
        clear_local()
        exported = {
            application["id"]: application
            for application in CoreHandler().export_workspace_applications(
                data["workspace"], BytesIO(), config
            )
        }
        with transaction.atomic():
            imported, _ = CoreHandler().import_applications_to_workspace(
                workspace,
                [exported[application.id] for application in applications],
                BytesIO(),
                config,
            )
        by_name = {
            workflow.name: workflow
            for application in imported
            if hasattr(application.specific, "workflows")
            for workflow in application.specific.workflows.all()
        }
        node = start_node_of(by_name["Source"])
        return node.service.specific.workflow_id, by_name

    source, target = data["source"].automation, data["target"].automation
    for order in [[source, target], [target, source]]:
        workflow_id, imported = import_into(other_workspace, order)
        assert workflow_id == imported["Target"].id
    assert import_into(other_workspace, [source])[0] is None
    # The installation of a template counts as a duplicate.
    assert import_into(other_workspace, [source], is_duplicate=True)[0] is None
    assert import_into(data["workspace"], [source])[0] is None


@pytest.mark.django_db
@pytest.mark.undo_redo
@override_settings(AUTOMATION_WORKFLOW_RATE_LIMITS=())
def test_undo_puts_the_workflow_back(data_fixture):
    session_id = "session-id"
    data = create_starting_workflow(data_fixture)
    user = data["user"] = data_fixture.create_user(session_id=session_id)
    data_fixture.create_user_workspace(user=user, workspace=data["workspace"])
    node, target = data["start_node"], data["target"]

    UpdateAutomationNodeActionType.do(user, node.id, {"service": {"workflow_id": None}})
    assert target_of(node) is None

    scope = UpdateAutomationNodeActionType.scope(data["source"].id)
    ActionHandler.undo(user, [scope], session_id)
    assert target_of(node) == target.id
    clear_local()
    ActionHandler.redo(user, [scope], session_id)
    assert target_of(node) is None


@pytest.mark.django_db
def test_two_workflows_that_start_each_other_stop_after_30_runs(
    data_fixture, settings, django_capture_on_commit_callbacks
):
    # The default, whatever this environment has.
    settings.AUTOMATION_MAX_CHAIN_LENGTH = base_settings.AUTOMATION_MAX_CHAIN_LENGTH
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ()
    data = create_starting_workflow(data_fixture)
    ping, automation = data["target"], data["target"].automation
    pong = data_fixture.create_automation_workflow(
        data["user"], automation=automation, trigger_type="http_trigger", name="Pong"
    )
    add_start_node(data_fixture, pong, ping)
    publish(pong)
    add_start_node(data_fixture, ping, pong)
    publish(ping)

    with django_capture_on_commit_callbacks(execute=True):
        history = run_source(data_fixture, data)

    assert history.status == "success"
    runs = AutomationWorkflowHistory.objects.exclude(id=history.id).order_by("id")
    # The source is the first of the 30.
    assert [run.chain_depth for run in runs] == list(range(1, 30))
    assert [run.original_workflow_id for run in runs] == ([ping.id, pong.id] * 15)[:29]
    assert [run.status for run in runs] == ["success"] * 28 + ["error"]
    details = {"code": "chain_too_long", "values": {"count": 30}}
    assert runs.last().message_details == details
    assert runs.last().halted
    # Only the first of the two makes rows, also in its last run, before it fails.
    assert data["table"].get_model().objects.count() == 15
