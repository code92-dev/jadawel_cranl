from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

import pytest

from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from tests.jadawel.contrib.automation.nodes.test_goto_node import (
    add_goto_node,
    create_goto_workflow,
)
from tests.jadawel.contrib.automation.nodes.test_node_retry import (
    BUSY,
    HTTP_DISPATCH,
    create_retrying_workflow,
)
from tests.jadawel.contrib.automation.nodes.test_wait_node import (
    create_waiting_workflow,
    requeue,
    suspend,
)


def run_command(*args):
    out = StringIO()
    call_command("end_waiting_runs", *args, stdout=out)
    return out.getvalue()


@pytest.mark.django_db
@patch(HTTP_DISPATCH, side_effect=BUSY)
def test_ends_waiting_and_retrying_runs(_mock, data_fixture):
    waiting = create_waiting_workflow(data_fixture, publish=True)
    suspend(waiting)
    add_goto_node(
        data_fixture, waiting["workflow"], waiting["wait_node"], waiting["wait_node"]
    )
    going_back = create_goto_workflow(data_fixture)["workflow"]
    retrying = create_retrying_workflow(data_fixture)
    AutomationNodeHandler().dispatch_node(
        retrying["http_node"].id, retrying["workflow_history"].id
    )
    other = create_retrying_workflow(data_fixture)["workflow_history"]

    output = run_command()

    assert "Would end:\n  1 waiting runs\n  1 runs that try a step again" in output
    assert f"workflow {waiting['workflow'].id} of automation" in output
    assert "editor, published (wait, goto)" in output
    assert f"workflow {going_back.id} of automation" in output
    assert "editor (goto)" in output
    assert "2 workflows with a step an older image may not know" in output
    assert AutomationWorkflowHistory.objects.filter(status="started").count() == 4

    output = run_command("--yes")

    assert "Ended:\n  1 waiting runs\n  1 runs that try a step again" in output
    for data in [waiting, retrying]:
        history = data["workflow_history"]
        history.refresh_from_db()
        assert (history.status, history.halted) == ("cancelled", True)
        assert "older version" in history.message
        assert history.node_histories.order_by("-id").first().status == "cancelled"
    other.refresh_from_db()
    assert other.status == "started"
    AutomationNodeHistory.objects.update(resume_at="2020-01-01T00:00:00Z")
    assert requeue() == []
    assert "Would end:\n  0 waiting runs\n  0 runs" in run_command()
