"""What the steps of a workflow may do with the account of their integration."""

from django.db import transaction

import pytest

from arabase.table_access.models import TableAccessLevel
from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.models import (
    AutomationNodeResult,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.database.rows.handler import RowHandler
from tests.jadawel.contrib.automation.nodes.test_many_rows_nodes import (
    create_data,
    create_rows,
    make_guest,
    result_of,
    run,
    saved,
    set_authorized_user,
)

STEPS = {
    "local_jadawel_list_rows": {},
    "local_jadawel_get_row": {"row_id": "'ROW'"},
    "local_jadawel_aggregate_rows": {"aggregation_type": "not_empty_count"},
    "local_jadawel_create_row": {},
    "local_jadawel_update_row": {"row_id": "'ROW'"},
    "local_jadawel_delete_row": {"row_id": "'ROW'"},
    "local_jadawel_create_rows": {"rows": '\'[{"Name": "New"}]\''},
    "local_jadawel_update_rows": {"rows": '\'[{"id": ROW, "Name": "New"}]\''},
}


def add_step(data_fixture, data, node_type, row, **kwargs):
    values = {
        key: value.replace("ROW", str(row.id))
        for key, value in STEPS[node_type].items()
    }
    if node_type == "local_jadawel_aggregate_rows":
        values["field"] = data["fields"]["Name"]
    return data_fixture.create_automation_node(
        type=node_type,
        workflow=data["workflow"],
        service_kwargs={
            "table": data["table"],
            "integration": data["integration"],
            **values,
            **kwargs,
        },
    )


@pytest.fixture
def data(data_fixture):
    """A row that is linked to a row of a table the guest was not granted."""

    data = create_data(data_fixture)
    [data["row"]] = create_rows(data, "Before")
    RowHandler().update_rows(
        data["user"],
        data["table"],
        [
            {
                "id": data["row"].id,
                data["fields"]["Client"].db_column: [data["client"].id],
            }
        ],
    )
    return data


@pytest.fixture
def guest(data_fixture, data):
    guest = data_fixture.create_user()
    make_guest(data_fixture, data, guest, {data["table"]: TableAccessLevel.EDITOR})
    set_authorized_user(data, guest)
    return guest


@pytest.mark.django_db
@pytest.mark.parametrize("node_type", list(STEPS))
def test_a_deactivated_account_can_do_nothing(data_fixture, data, node_type):
    add_step(data_fixture, data, node_type, data["row"])
    data["user"].is_active = False
    data["user"].save()

    history = run(data_fixture, data)

    assert history.status == "error"
    assert "The account of the integration is deactivated" in history.message
    assert saved(data) == [("Before",)]

    data["user"].is_active = True
    data["user"].save()
    assert run(data_fixture, data).status == "success"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "node_type",
    [
        "local_jadawel_list_rows",
        "local_jadawel_get_row",
        "local_jadawel_create_row",
        "local_jadawel_update_row",
    ],
)
def test_a_guest_does_not_read_hidden_fields(data_fixture, data, node_type):
    node = add_step(data_fixture, data, node_type, data["row"])

    def read():
        assert run(data_fixture, data).status == "success"
        result = result_of(node)
        return result["results"][0] if "results" in result else result

    before = read()
    assert "Client" in before

    guest = data_fixture.create_user()
    make_guest(data_fixture, data, guest, {data["table"]: TableAccessLevel.EDITOR})
    set_authorized_user(data, guest)

    after = read()
    assert "Client" not in after and "Sara" not in str(after)
    # Everything else is still there.
    assert set(before) - set(after) == {"Client"}


@pytest.mark.django_db
def test_a_guest_does_not_read_a_hidden_field_that_is_filtered_on(
    data_fixture, data, guest
):
    node = add_step(data_fixture, data, "local_jadawel_list_rows", data["row"])
    data_fixture.create_local_jadawel_table_service_filter(
        service=node.service.specific,
        field=data["fields"]["Client"],
        type="not_empty",
        value="''",
        order=0,
    )

    assert run(data_fixture, data).status == "success"
    [row] = result_of(node)["results"]
    assert "Client" not in row and row["Name"] == "Before"


@pytest.mark.django_db
def test_a_guest_does_not_summarize_a_hidden_field(data_fixture, data, guest):
    add_step(
        data_fixture,
        data,
        "local_jadawel_aggregate_rows",
        data["row"],
        field=data["fields"]["Client"],
    )

    history = run(data_fixture, data)

    assert history.status == "error"
    assert "The user of the integration can't see the field" in history.message
    assert not AutomationNodeResult.objects.filter(
        node_history__workflow_history=history, result__has_key="result"
    ).exists()


@pytest.mark.django_db
def test_a_step_that_uses_a_hidden_field_does_not_get_it(data_fixture, data, guest):
    first = add_step(data_fixture, data, "local_jadawel_get_row", data["row"])
    column = data["fields"]["Client"].db_column
    second = add_step(data_fixture, data, "local_jadawel_create_row", data["row"])
    second.service.specific.field_mappings.create(
        field=data["fields"]["Name"],
        value=f"get('previous_node.{first.id}.{column}.0.value')",
    )

    run(data_fixture, data)

    assert "Sara" not in str(saved(data))


@pytest.mark.django_db
@pytest.mark.parametrize("as_guest", [False, True])
def test_the_rows_a_workflow_starts_with_have_no_hidden_fields(
    data_fixture, as_guest, django_capture_on_commit_callbacks
):
    data = create_data(data_fixture, trigger_type="local_jadawel_rows_created")
    trigger = data["workflow"].get_trigger().service.specific
    trigger.table, trigger.integration = data["table"], data["integration"]
    trigger.save()
    if as_guest:
        guest = data_fixture.create_user()
        make_guest(data_fixture, data, guest, {data["table"]: TableAccessLevel.EDITOR})
        set_authorized_user(data, guest)
    clear_local()
    with transaction.atomic():
        AutomationWorkflowHandler().publish(data["workflow"])
    clear_local()

    with django_capture_on_commit_callbacks(execute=True):
        RowHandler().create_rows(
            data["user"],
            data["table"],
            [{data["fields"]["Client"].db_column: [data["client"].id]}],
        )

    run_of_workflow = AutomationWorkflowHistory.objects.get(
        original_workflow=data["workflow"]
    )
    [row] = run_of_workflow.event_payload["results"]
    assert "Name" in row
    assert ("Client" in row) is not as_guest
    assert ("Sara" in str(row)) is not as_guest
