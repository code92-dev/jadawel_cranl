import json
from io import BytesIO
from unittest.mock import patch

from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import translation

import pytest

from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.config.celery import clear_local
from jadawel.contrib.automation.history.models import (
    AutomationNodeHistory,
    AutomationNodeResult,
    AutomationWorkflowHistory,
)
from jadawel.contrib.automation.nodes.actions import UpdateAutomationNodeActionType
from jadawel.contrib.automation.nodes.handler import AutomationNodeHandler
from jadawel.contrib.automation.nodes.service import AutomationNodeService
from jadawel.contrib.automation.workflows.handler import AutomationWorkflowHandler
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.rows.signals import rows_created
from jadawel.contrib.integrations.local_jadawel.many_rows import (
    LocalJadawelManyRowsServiceType,
)
from jadawel.core.action.handler import ActionHandler
from jadawel.core.handler import CoreHandler
from jadawel.core.registries import ImportExportConfig
from jadawel.core.services.exceptions import RemoteBusyDispatchException
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.user_files.handler import UserFileHandler
from tests.jadawel.contrib.automation.run_utils import run_workflow

CREATE = "local_jadawel_create_rows"
UPDATE = "local_jadawel_update_rows"


def create_data(data_fixture, trigger_type="periodic"):
    """A workflow of an admin, and a table with fields of the common types."""

    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)
    workflow = data_fixture.create_automation_workflow(
        user,
        automation=data_fixture.create_automation_application(
            user=user, workspace=workspace
        ),
        trigger_type=trigger_type,
    )
    database = data_fixture.create_database_application(workspace=workspace)
    table, other_table = [
        data_fixture.create_database_table(database=database) for _ in range(2)
    ]
    fields = {
        "Name": data_fixture.create_text_field(table=table, name="Name", primary=True)
    }
    other_name = data_fixture.create_text_field(
        table=other_table, name="Name", primary=True
    )

    def create(type_name, name, **values):
        fields[name] = FieldHandler().create_field(
            user, table, type_name, name=name, **values
        )

    create("number", "Age")
    create("boolean", "Active")
    create("date", "Due")
    options = [{"id": -1, "value": "New", "color": "red"}]
    create("single_select", "Status", select_options=options)
    create("multiple_select", "Tags", select_options=options)
    create("link_row", "Client", link_row_table=other_table)
    create("formula", "Loud", formula="upper(field('Name'))")
    [client] = (
        RowHandler()
        .create_rows(user, other_table, [{other_name.db_column: "Sara"}])
        .created_rows
    )
    return {
        "user": user,
        "workspace": workspace,
        "workflow": workflow,
        "integration": data_fixture.create_local_jadawel_integration(
            user=user, authorized_user=user, application=workflow.automation
        ),
        "table": table,
        "other_table": other_table,
        "client": client,
        "fields": fields,
    }


def add_node(data_fixture, data, node_type, rows, **kwargs):
    if not isinstance(rows, str):
        rows = f"'{json.dumps(rows)}'"
    return data_fixture.create_automation_node(
        type=node_type,
        workflow=data["workflow"],
        service_kwargs={
            "table": data["table"],
            "integration": data["integration"],
            "rows": rows,
        },
        **kwargs,
    )


def run(data_fixture, data):
    clear_local()
    history = data_fixture.create_automation_workflow_history(
        workflow=data["workflow"], event_payload=None
    )
    return run_workflow(data["workflow"], history)


def result_of(node):
    result = AutomationNodeResult.objects.filter(node_history__node_id=node.id)
    return result.latest("id").result


def saved(data, *names):
    names = names or ("Name",)
    model = data["table"].get_model()
    return [
        tuple(getattr(row, data["fields"][name].db_column) for name in names)
        for row in model.objects.order_by("id")
    ]


def create_rows(data, *names):
    column = data["fields"]["Name"].db_column
    return (
        RowHandler()
        .create_rows(data["user"], data["table"], [{column: name} for name in names])
        .created_rows
    )


@pytest.mark.django_db
def test_adds_and_updates_rows(data_fixture):
    data = create_data(data_fixture)
    fields = data["fields"]
    add = add_node(
        data_fixture,
        data,
        CREATE,
        [
            {"Name": "A", "Age": "5", "Active": True, "Due": "2026-01-31"},
            {fields["Name"].db_column: "B", str(fields["Age"].id): 7},
            {"Name": "C", "Status": "New", "Client": "Sara", "Tags": ["New"]},
        ],
    )

    history = run(data_fixture, data)

    assert (history.status, history.message) == ("success", "")
    assert [
        (name, age, active, str(due))
        for name, age, active, due in saved(data, "Name", "Age", "Active", "Due")
    ] == [
        ("A", 5, True, "2026-01-31"),
        ("B", 7, False, "None"),
        ("C", None, False, "None"),
    ]
    result = result_of(add)
    assert result["has_next_page"] is False
    first, _, last = result["results"]
    assert (first["Name"], first["Loud"], first["Age"]) == ("A", "A", 5)
    assert last["Status"]["value"] == "New"
    assert [tag["value"] for tag in last["Tags"]] == ["New"]
    assert [client["id"] for client in last["Client"]] == [data["client"].id]

    AutomationNodeService().delete_node(data["user"], add.id)
    clear_local()
    data["workflow"].refresh_from_db()
    update = add_node(
        data_fixture,
        data,
        UPDATE,
        [
            {"id": str(last["id"]), "Name": "C2", "Status": None, "Client": []},
            {"id": first["id"], "Age": None},
        ],
    )

    history = run(data_fixture, data)

    assert (history.status, history.message) == ("success", "")
    assert saved(data, "Name", "Age", "Status") == [
        ("A", None, None),
        ("B", 7, None),
        ("C2", None, None),
    ]
    assert [row["id"] for row in result_of(update)["results"]] == [
        last["id"],
        first["id"],
    ]
    assert result_of(update)["results"][0]["Client"] == []


@pytest.mark.django_db
def test_rows_of_an_earlier_step_can_be_used_as_they_are(data_fixture):
    data = create_data(data_fixture)
    user, table = data["user"], data["table"]
    user_file = UserFileHandler().upload_user_file(user, "a.txt", BytesIO(b"a"))
    fields = data["fields"]
    fields["Files"] = FieldHandler().create_field(user, table, "file", name="Files")
    option = fields["Status"].select_options.get()
    tag = fields["Tags"].select_options.get()
    RowHandler().create_rows(
        user,
        table,
        [
            {
                fields["Name"].db_column: "A",
                fields["Age"].db_column: 5,
                fields["Active"].db_column: True,
                fields["Due"].db_column: "2026-01-31",
                fields["Status"].db_column: option.id,
                fields["Tags"].db_column: [tag.id],
                fields["Client"].db_column: [data["client"].id],
                fields["Files"].db_column: [
                    {"name": user_file.name, "visible_name": "a.txt"}
                ],
            },
            {fields["Name"].db_column: "B"},
        ],
    )
    reader = data_fixture.create_automation_node(
        type="local_jadawel_list_rows",
        workflow=data["workflow"],
        service=data_fixture.create_local_jadawel_list_rows_service(
            table=table, integration=data["integration"], default_result_count=20
        ),
    )
    rows = f"get('previous_node.{reader.id}')"
    update = add_node(data_fixture, data, UPDATE, rows)
    add = add_node(data_fixture, data, CREATE, rows)

    history = run(data_fixture, data)

    assert (history.status, history.message) == ("success", "")

    def without_ids(node):
        return [
            {k: v for k, v in row.items() if k not in ("id", "order")}
            for row in result_of(node)["results"]
        ]

    assert result_of(update) == result_of(reader)
    assert without_ids(add) == without_ids(reader)
    assert table.get_model().objects.count() == 4


@pytest.mark.django_db
@pytest.mark.parametrize("node_type", [CREATE, UPDATE])
def test_no_rows_is_not_an_error(data_fixture, node_type):
    data = create_data(data_fixture)
    node = add_node(data_fixture, data, node_type, [])

    assert run(data_fixture, data).status == "success"
    assert result_of(node) == {"results": [], "has_next_page": False}
    assert saved(data) == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "node_type,rows,message",
    [
        (CREATE, "''", "The rows have to be a list"),
        (CREATE, "'A, B'", "The rows have to be a list"),
        (CREATE, [{"Name": "A"}, "B"], "Row 2: It has to be an object"),
        (
            CREATE,
            [{"Name": "A"}, {"Nam": "B"}],
            'Row 2: The table has no field "Nam". Nothing was saved.',
        ),
        (
            CREATE,
            [{"Name": "A"}, {"Name": "B", "Age": "x"}],
            'Row 2: Value error for field "Age"',
        ),
        (CREATE, [{"Name": "A"}, {"Status": "?"}], 'Row 2: Value error for field "S'),
        (CREATE, [{"Name": "A"}, {"Due": "soon"}], 'Row 2: Value error for field "D'),
        (CREATE, [{"X": 1}] * 7, "2 more rows failed. Nothing was saved."),
        *[
            (
                node_type,
                [
                    {"id": "FIRST", "Name": "A", "Client": "Sara"},
                    {"id": 999999, "Name": "B", "Client": value},
                ],
                f'Row 2: Value error for field "Client": The linked table has no row '
                f"{message}. Nothing was saved.",
            )
            for node_type in [CREATE, UPDATE]
            for value, message in [
                ("Nobody", '"Nobody"'),
                (["Sara", "Nobody"], '"Nobody"'),
                ("999999", '"999999"'),
                (999999, "with the id 999999"),
                ([{"id": 999999, "value": "Sara"}], "with the id 999999"),
                (2**70, f"with the id {2**70}"),
                (-1, "with the id -1"),
            ]
        ],
        (UPDATE, [{"Name": "A"}], 'Row 1: It needs the id of the row to update as "id'),
        (UPDATE, [{"id": 1.5}], "Row 1: It needs the id"),
        (UPDATE, [{"id": True}], "Row 1: It needs the id"),
        (UPDATE, [{"id": 1}, {"id": "1"}], "Row 2: Row 1 already has the id 1."),
        (
            UPDATE,
            [{"id": "FIRST", "Name": "Z"}, {"id": 999999, "Name": "Y"}],
            "Row 2: The row with id 999999 does not exist. Nothing was saved.",
        ),
    ],
)
def test_nothing_is_saved_when_a_row_is_wrong(data_fixture, node_type, rows, message):
    data = create_data(data_fixture)
    [row] = create_rows(data, "Before")
    if isinstance(rows, list):
        rows = json.loads(json.dumps(rows).replace('"FIRST"', str(row.id)))
    add_node(data_fixture, data, node_type, rows)

    history = run(data_fixture, data)

    assert history.status == "error"
    assert message in history.message
    assert saved(data) == [("Before",)]
    assert "Unexpected" not in history.message
    assert "Nothing was saved." in history.message or "to be a list" in message


@pytest.mark.django_db
def test_the_wrong_rows_are_stored_with_the_message(data_fixture):
    data = create_data(data_fixture)
    add_node(data_fixture, data, CREATE, [{"Name": "A"}, {"Nam": "B"}])

    history = run(data_fixture, data)

    error = history.message_details["values"]["error"]
    assert error == {
        "code": "rows_failed",
        "values": {
            "errors": [
                {
                    "code": "row_error",
                    "values": {
                        "row": 2,
                        "error": {
                            "code": "field_not_found",
                            "values": {"field": "Nam"},
                        },
                    },
                }
            ]
        },
    }


@pytest.mark.django_db
def test_linked_rows_by_id_and_name_take_one_query(data_fixture):
    data = create_data(data_fixture)
    table, client = data["table"], data["client"]
    # The first row with a name counts, and a row can link to one row only here.
    second = (
        data["other_table"]
        .get_model()
        .objects.create(
            **{data["other_table"].field_set.get(primary=True).db_column: "Sara"}
        )
    )
    data["fields"]["Owner"] = FieldHandler().create_field(
        data["user"],
        table,
        "link_row",
        name="Owner",
        link_row_table=data["other_table"],
        link_row_multiple_relationships=False,
    )
    rows = [
        {"Client": ["Sara ", "Sara"], "Owner": second.id},
        {"Client": second.id, "Owner": []},
        {"Client": [second.id, client.id], "Owner": "Sara"},
    ]
    add_node(data_fixture, data, CREATE, rows)
    linked_table = f'FROM "{client._meta.db_table}"'

    with CaptureQueriesContext(connection) as queries:
        with patch.object(LocalJadawelManyRowsServiceType, "dispatch_transform"):
            run(data_fixture, data)
    names_read = [
        query["sql"]
        for query in queries
        if linked_table in query["sql"] and "Sara" in query["sql"]
    ]
    assert len(names_read) == 1

    def linked(row, name):
        manager = getattr(row, data["fields"][name].db_column)
        return sorted(manager.values_list("id", flat=True))

    saved_rows = table.get_model().objects.order_by("id")
    assert [(linked(row, "Client"), linked(row, "Owner")) for row in saved_rows] == [
        ([client.id], [second.id]),
        ([second.id], []),
        ([client.id, second.id], [client.id]),
    ]


@pytest.mark.django_db
def test_linked_rows_without_names_need_an_id(data_fixture):
    data = create_data(data_fixture)
    other_table, user = data["other_table"], data["user"]
    primary = other_table.field_set.get(primary=True)
    FieldHandler().update_field(user, primary.specific, new_type_name="number")
    add_node(data_fixture, data, CREATE, [{"Client": "Sara"}])
    assert 'The linked table has no row "Sara"' in run(data_fixture, data).message

    FieldHandler().update_field(
        user,
        other_table.field_set.get(primary=True).specific,
        new_type_name="multiple_select",
    )
    assert "Use the id instead" in run(data_fixture, data).message
    assert saved(data) == []


@pytest.mark.django_db
def test_files_are_not_fetched_from_a_web_address(data_fixture):
    data = create_data(data_fixture)
    FieldHandler().create_field(data["user"], data["table"], "file", name="Files")
    file = {"__file__": True, "name": "a", "url": "https://example.com/a.png"}
    add_node(data_fixture, data, CREATE, [{"Files": [file]}])

    with patch.object(UserFileHandler, "upload_user_file_by_url") as mock_upload:
        history = run(data_fixture, data)

    mock_upload.assert_not_called()
    assert "Files can't be fetched from a web address" in history.message
    assert saved(data) == []


@pytest.mark.django_db
def test_the_number_of_rows_is_limited(data_fixture, settings):
    settings.AUTOMATION_MAX_ROWS_PER_STEP = 2
    data = create_data(data_fixture)
    add_node(data_fixture, data, CREATE, [{"Name": "A"}] * 3)

    history = run(data_fixture, data)

    assert history.status == "error"
    assert (
        "There are 3 rows, but this step can save 2 at once at most. Nothing was saved."
    ) in history.message
    assert saved(data) == []


@pytest.mark.django_db
def test_a_retry_does_not_add_the_rows_twice(data_fixture):
    data = create_data(data_fixture)
    node = add_node(
        data_fixture,
        data,
        CREATE,
        [{"Name": "A"}, {"Name": "B"}],
        on_failure="retry",
        max_retries=2,
    )
    transform = LocalJadawelManyRowsServiceType.dispatch_transform
    counts = []

    def fail_after_saving(self, dispatch_data):
        counts.append(data["table"].get_model().objects.count())
        if len(counts) < 3:
            raise RemoteBusyDispatchException("Too busy")
        return transform(self, dispatch_data)

    with patch.object(
        LocalJadawelManyRowsServiceType, "dispatch_transform", fail_after_saving
    ):
        history = run(data_fixture, data)

    assert history.status == "success"
    # What the failed attempts saved was gone before the next one.
    assert counts == [2, 2, 2]
    assert saved(data) == [("A",), ("B",)]
    histories = AutomationNodeHistory.objects.filter(node_id=node.id)
    assert histories.count() == 3


@pytest.mark.django_db
@pytest.mark.parametrize("node_type", [CREATE, UPDATE])
def test_there_is_no_retry_condition(data_fixture, node_type):
    data = create_data(data_fixture)
    node = add_node(data_fixture, data, node_type, [])

    assert not node.get_type().supports_retry_condition
    assert "retry_condition" not in node.get_type().allowed_fields


@pytest.mark.django_db
def test_a_step_that_triggers_its_own_workflow_stops(
    data_fixture, settings, django_capture_on_commit_callbacks
):
    settings.AUTOMATION_MAX_CHAIN_LENGTH = 3
    settings.AUTOMATION_WORKFLOW_RATE_LIMITS = ()
    data = create_data(data_fixture, trigger_type="local_jadawel_rows_created")
    add_node(data_fixture, data, CREATE, [{"Name": "A"}, {"Name": "B"}])
    clear_local()
    with transaction.atomic():
        published = AutomationWorkflowHandler().publish(data["workflow"])
    service = published.get_trigger().service.specific
    service.table = data["table"]
    service.save()
    clear_local()

    with django_capture_on_commit_callbacks(execute=True):
        create_rows(data, "First")

    runs = AutomationWorkflowHistory.objects.filter(
        original_workflow=data["workflow"]
    ).order_by("id")
    assert [run.status for run in runs] == ["success"] * 3 + ["error"]
    assert "chain of 3 runs at most" in runs.last().message
    assert len(saved(data)) == 1 + 3 * 2


@pytest.mark.django_db
@pytest.mark.parametrize("node_type", [CREATE, UPDATE])
@pytest.mark.parametrize(
    "role", ["outsider", "nobody", TableAccessLevel.VIEWER, "other table"]
)
def test_needs_the_right_to_save_rows(data_fixture, node_type, role):
    data = create_data(data_fixture)
    [row] = create_rows(data, "Before")
    member = data_fixture.create_user()
    if role in [TableAccessLevel.VIEWER, "other table"]:
        make_guest(
            data_fixture,
            data,
            member,
            {data["table"]: role}
            if role == TableAccessLevel.VIEWER
            else {data["other_table"]: TableAccessLevel.EDITOR},
        )
    set_authorized_user(data, None if role == "nobody" else member)
    # The unknown field must not be reported to someone without access to the table.
    add_node(data_fixture, data, node_type, [{"id": row.id, "Name": "Z", "X": 1}])

    history = run(data_fixture, data)

    assert history.status == "error"
    assert "The user of the integration isn't allowed to do this" in history.message
    assert "X" not in history.message
    assert saved(data) == [("Before",)]


def make_guest(data_fixture, data, user, grants):
    workspace_user = data_fixture.create_user_workspace(
        workspace=data["workspace"],
        user=user,
        permissions=WORKSPACE_USER_PERMISSION_GUEST,
    )
    for table, level in grants.items():
        TableGrant.objects.create(
            workspace_user=workspace_user, table=table, level=level
        )


def set_authorized_user(data, user):
    data["integration"].authorized_user = user
    data["integration"].save()


@pytest.mark.django_db
@pytest.mark.parametrize("node_type", [CREATE, UPDATE])
def test_fields_hidden_from_a_guest_are_not_saved_and_not_returned(
    data_fixture, node_type
):
    data = create_data(data_fixture)
    [row] = create_rows(data, "Before")
    client_field = data["fields"]["Client"]
    RowHandler().update_rows(
        data["user"],
        data["table"],
        [{"id": row.id, client_field.db_column: [data["client"].id]}],
    )
    guest = data_fixture.create_user()
    make_guest(data_fixture, data, guest, {data["table"]: TableAccessLevel.EDITOR})
    set_authorized_user(data, guest)

    def save(values):
        node = add_node(data_fixture, data, node_type, [{"id": row.id, **values}])
        history = run(data_fixture, data)
        clear_local()
        return node, history

    node, history = save({"Name": "Guest"})
    assert (history.status, history.message) == ("success", "")
    [returned] = result_of(node)["results"]
    assert returned["Name"] == "Guest"
    assert "Age" in returned
    assert "Client" not in returned
    AutomationNodeService().delete_node(data["user"], node.id)
    clear_local()
    data["workflow"].refresh_from_db()

    count = len(saved(data))
    for key in ["Client", client_field.db_column, str(client_field.id)]:
        node, history = save({"Name": "Z", key: []})
        # The same as for a field that doesn't exist.
        assert f'The table has no field "{key}". Nothing was saved.' in history.message
        AutomationNodeService().delete_node(data["user"], node.id)
        clear_local()
        data["workflow"].refresh_from_db()
    assert len(saved(data)) == count
    assert ("Z",) not in saved(data)


@pytest.mark.django_db
def test_a_trashed_table_or_integration_gives_a_message(data_fixture):
    data = create_data(data_fixture)
    add_node(data_fixture, data, CREATE, [{"Name": "A"}])
    user, workspace, table = data["user"], data["workspace"], data["table"]

    TrashHandler.trash(user, workspace, table.database, table)
    history = run(data_fixture, data)
    assert history.status == "error"
    assert "The selected table is trashed" in history.message

    TrashHandler.restore_item(user, "table", table.id)
    TrashHandler.trash(
        user, workspace, data["workflow"].automation, data["integration"]
    )
    history = run(data_fixture, data)
    assert history.status == "error"
    assert "The integration used by this service is in the trash" in history.message


@pytest.mark.django_db(transaction=True)
def test_copies_keep_the_rows_and_the_table(data_fixture):
    data = create_data(data_fixture)
    node = add_node(data_fixture, data, CREATE, [{"Name": "A"}])
    add_node(
        data_fixture,
        data,
        UPDATE,
        f"get('previous_node.{node.id}.0.{data['fields']['Name'].db_column}')",
    )
    clear_local()

    def check(workflow, table):
        clear_local()
        created, updated = [
            node
            for node in AutomationNodeHandler().get_nodes(workflow)
            if node.get_type().type in [CREATE, UPDATE]
        ]
        if created.get_type().type == UPDATE:
            created, updated = updated, created
        assert created.service.specific.table_id == table.id
        assert created.service.specific.rows["formula"] == '\'[{"Name": "A"}]\''
        name_field = table.field_set.get(name="Name")
        assert updated.service.specific.rows["formula"] == (
            f"get('previous_node.{created.id}.0.{name_field.db_column}')"
        )

    check(
        AutomationWorkflowHandler().duplicate_workflow(data["workflow"]), data["table"]
    )
    clear_local()
    with transaction.atomic():
        published = AutomationWorkflowHandler().publish(data["workflow"])
    check(published, data["table"])

    clear_local()
    workspace = data["workspace"]
    copy = data_fixture.create_workspace(user=data["user"])
    config = ImportExportConfig(include_permission_data=False)
    exported = CoreHandler().export_workspace_applications(workspace, BytesIO(), config)
    exported.sort(key=lambda application: application["type"] != "database")
    with transaction.atomic():
        imported, _ = CoreHandler().import_applications_to_workspace(
            copy, exported, BytesIO(), config
        )
    [database, automation] = [application.specific for application in imported]
    check(
        automation.workflows.get(name=data["workflow"].name),
        database.table_set.get(name=data["table"].name),
    )


@pytest.mark.django_db
def test_the_most_rows_take_one_signal_and_few_queries(
    data_fixture, settings, django_assert_max_num_queries
):
    """A step holds the only worker of a small server, so it can't be slow."""

    data = create_data(data_fixture)
    amount = settings.AUTOMATION_MAX_ROWS_PER_STEP
    rows = [
        {
            "Name": f"Row {number}",
            "Age": number,
            "Status": "New",
            "Tags": ["New"],
            "Client": "Sara",
        }
        for number in range(amount)
    ]
    add_node(data_fixture, data, CREATE, rows)
    received = []

    def receive(sender, rows, **kwargs):
        received.append(len(rows))

    rows_created.connect(receive)
    try:
        with django_assert_max_num_queries(150):
            history = run(data_fixture, data)
    finally:
        rows_created.disconnect(receive)

    assert (history.status, history.message) == ("success", "")
    assert received == [amount]
    assert len(saved(data)) == amount


@pytest.mark.django_db
@pytest.mark.undo_redo
def test_undo_puts_the_rows_and_the_table_back(data_fixture):
    session_id = "session-id"
    data = create_data(data_fixture)
    user = data_fixture.create_user(session_id=session_id)
    data_fixture.create_user_workspace(user=user, workspace=data["workspace"])
    node = add_node(data_fixture, data, CREATE, [{"Name": "A"}])

    def current():
        clear_local()
        service = AutomationNodeHandler().get_node(node.id).service.specific
        return service.table_id, service.rows["formula"]

    before = current()
    after = (data["other_table"].id, "'[]'")
    UpdateAutomationNodeActionType.do(
        user, node.id, {"service": {"table_id": after[0], "rows": after[1]}}
    )
    assert current() == after

    scope = UpdateAutomationNodeActionType.scope(data["workflow"].id)
    ActionHandler.undo(user, [scope], session_id)
    assert current() == before
    ActionHandler.redo(user, [scope], session_id)
    assert current() == after


@pytest.mark.django_db
@pytest.mark.parametrize("as_one_row", [False, True])
@pytest.mark.parametrize(
    "field_name,value,text,code",
    [
        ("Age", "x", "A valid number is required.", "value_not_a_number"),
        ("Age", -5, "Ensure this value is greater than or", "value_too_small"),
        ("Due", "soon", "Value cannot be converted to a date", "value_not_a_date"),
        ("Status", "?", "The provided ", "value_not_an_option"),
    ],
)
def test_the_reason_is_stored_for_readers_of_every_language(
    data_fixture, as_one_row, field_name, value, text, code
):
    """The default language of the server, and so of its workers, is Arabic."""

    data = create_data(data_fixture)
    field = FieldHandler().update_field(
        data["user"], data["fields"][field_name].specific, name="عدد"
    )
    if as_one_row:
        node = data_fixture.create_local_jadawel_create_row_action_node(
            workflow=data["workflow"],
            service_kwargs={
                "table": data["table"],
                "integration": data["integration"],
            },
        )
        node.service.specific.field_mappings.create(field=field, value=f"'{value}'")
    else:
        add_node(data_fixture, data, CREATE, [{"عدد": value}])

    with translation.override("ar"):
        history = run(data_fixture, data)

    error = history.message_details["values"]["error"]
    if not as_one_row:
        [row_error] = error["values"]["errors"]
        error = row_error["values"]["error"]
    assert error["code"] == "field_value_error"
    assert error["values"]["field"] == "عدد"
    assert error["values"]["error"]["code"] == code
    assert f'Value error for field "عدد": {text}' in history.message
