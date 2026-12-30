"""One broken workflow must not stop the schedules or webhooks of the others."""

from datetime import datetime, timezone
from unittest.mock import patch

from django.db import IntegrityError, connection, transaction

import pytest
from freezegun import freeze_time

from jadawel.contrib.automation.history.models import AutomationWorkflowHistory
from jadawel.contrib.automation.workflows.constants import WorkflowState
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.integrations.core.constants import PERIODIC_INTERVAL_MINUTE
from jadawel.contrib.integrations.core.models import CorePeriodicService
from jadawel.contrib.integrations.core.service_types import (
    CoreHTTPTriggerServiceType,
    CoreInboundEmailTriggerServiceType,
)
from jadawel.contrib.integrations.tasks import call_periodic_services_that_are_due
from jadawel.core.services.registries import service_type_registry
from jadawel.core.trash.handler import TrashHandler

DUE = datetime(2025, 2, 15, 10, 30, tzinfo=timezone.utc)


def _publish_scheduled_workflow(data_fixture):
    """A published workflow of its own customer, scheduled for `DUE`."""

    user = data_fixture.create_user()
    workflow = data_fixture.create_automation_workflow(
        user=user,
        trigger_type="periodic",
        trigger_service_kwargs={
            "interval": PERIODIC_INTERVAL_MINUTE,
            "minute": 1,
            "next_run_at": DUE,
        },
    )
    with transaction.atomic():
        published = AutomationWorkflowHandler().publish(workflow)
    service = published.get_trigger().service.specific
    CorePeriodicService.objects.exclude(id=service.id).filter(
        automation_workflow_node__workflow=workflow
    ).update(next_run_at=datetime(2100, 1, 1, tzinfo=timezone.utc))
    CorePeriodicService.objects.filter(id=service.id).update(next_run_at=DUE)
    return user, workflow, published, service


def _run_schedules():
    with (
        freeze_time("2025-02-15 10:30:45"),
        patch(
            "jadawel.contrib.automation.workflows.handler.start_workflow_celery_task"
        ),
    ):
        call_periodic_services_that_are_due()


@pytest.mark.django_db(transaction=True)
def test_trashed_workflow_does_not_stop_other_schedules(data_fixture):
    user, trashed, _, trashed_service = _publish_scheduled_workflow(data_fixture)
    _, healthy, _, healthy_service = _publish_scheduled_workflow(data_fixture)
    TrashHandler.trash(user, trashed.automation.workspace, trashed.automation, trashed)

    _run_schedules()

    healthy_service.refresh_from_db()
    assert healthy_service.last_periodic_run == DUE
    histories = AutomationWorkflowHistory.objects.all()
    assert [h.original_workflow_id for h in histories] == [healthy.id]
    trashed_service.refresh_from_db()
    assert trashed_service.last_periodic_run is None


@pytest.mark.django_db(transaction=True)
def test_failing_workflow_does_not_stop_other_schedules(data_fixture):
    _, _, broken, broken_service = _publish_scheduled_workflow(data_fixture)
    _, healthy, _, healthy_service = _publish_scheduled_workflow(data_fixture)

    start = AutomationWorkflowHandler.async_start_workflow

    def fail_for_broken(self, workflow, *args, **kwargs):
        if workflow.id == broken.id:
            # A database error also breaks the transaction it happens in.
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 / 0")
        return start(self, workflow, *args, **kwargs)

    with patch.object(
        AutomationWorkflowHandler, "async_start_workflow", fail_for_broken
    ):
        _run_schedules()

    healthy_service.refresh_from_db()
    assert healthy_service.last_periodic_run == DUE
    histories = AutomationWorkflowHistory.objects.all()
    assert [h.original_workflow_id for h in histories] == [healthy.id]
    # It is tried again on its next scheduled time rather than every minute.
    broken_service.refresh_from_db()
    assert broken_service.next_run_at > DUE


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "impossible_schedule",
    [
        # Only an edited export can hold these: the API refuses them.
        {"interval": "DAY", "hour": 99},
        {"next_run_at": datetime(1, 1, 2, tzinfo=timezone.utc)},
    ],
)
def test_impossible_schedule_does_not_stop_other_schedules(
    data_fixture, impossible_schedule
):
    _, _, _, broken_service = _publish_scheduled_workflow(data_fixture)
    _, healthy, _, healthy_service = _publish_scheduled_workflow(data_fixture)
    CorePeriodicService.objects.filter(id=broken_service.id).update(
        **impossible_schedule
    )

    _run_schedules()

    healthy_service.refresh_from_db()
    assert healthy_service.last_periodic_run == DUE
    histories = AutomationWorkflowHistory.objects.all()
    assert healthy.id in [h.original_workflow_id for h in histories]
    # It isn't due again the next minute.
    broken_service.refresh_from_db()
    assert broken_service.next_run_at > DUE


@pytest.mark.django_db
def test_other_triggers_still_report_a_failure(data_fixture):
    workflow = data_fixture.create_automation_workflow(
        state=WorkflowState.LIVE, trigger_type="http_trigger"
    )
    service = workflow.get_trigger().service.specific
    service_type = service_type_registry.get(CoreHTTPTriggerServiceType.type)

    with (
        patch.object(
            AutomationWorkflowHandler,
            "async_start_workflow",
            side_effect=IntegrityError("nope"),
        ),
        pytest.raises(IntegrityError),
        transaction.atomic(),
    ):
        service_type.on_event([service], {"method": "POST"})


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "service_type_name", [CoreHTTPTriggerServiceType.type, "email_trigger"]
)
def test_published_trigger_still_starts_after_a_test_run(
    data_fixture, service_type_name
):
    workflow = data_fixture.create_automation_workflow(trigger_type=service_type_name)
    handler = AutomationWorkflowHandler()
    with transaction.atomic():
        published = handler.publish(workflow)
        # A test run runs a copy of the draft, which is newer than the live version.
        test_clone = handler._clone_workflow(workflow, WorkflowState.TEST_CLONE)[0]
    assert test_clone.id > published.automation_id

    with patch(
        "jadawel.contrib.automation.workflows.handler.start_workflow_celery_task"
    ):
        trigger_service = published.get_trigger().service.specific
        if service_type_name == CoreHTTPTriggerServiceType.type:
            service, history = service_type_registry.get(
                service_type_name
            ).process_webhook_request(
                trigger_service.uid, {"method": "POST"}, simulate=False
            )
            assert service.id == trigger_service.id
            assert history.workflow_id == published.id
        else:
            from jadawel.contrib.integrations.core.inbound_email import InboundEmail

            service_type_registry.get(
                CoreInboundEmailTriggerServiceType.type
            ).process_inbound_email(
                trigger_service.token, InboundEmail(rcpt_to="a@b.c")
            )

    history = AutomationWorkflowHistory.objects.get()
    assert history.workflow_id == published.id
    assert history.is_test_run is False
