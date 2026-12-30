import json
from unittest.mock import patch

from django.urls import reverse

import pytest

from jadawel.contrib.builder.workflow_actions.handler import (
    BuilderWorkflowActionHandler,
)
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.contrib.builder.workflow_actions.service import (
    BuilderWorkflowActionService,
)
from jadawel.core.action.models import Action
from jadawel.core.models import TrashEntry
from jadawel.core.services.models import Service
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.workflow_actions.exceptions import WorkflowActionDoesNotExist

from .helpers import SESSION, redo, remove_from_workspace, undo, undo_fails

BROADCAST = (
    "jadawel.contrib.builder.ws.workflow_actions.signals.broadcast_to_permitted_users"
)


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def page(data_fixture, user):
    return data_fixture.create_builder_page(user=user)


@pytest.fixture
def button(data_fixture, page):
    return data_fixture.create_builder_button_element(page=page)


@pytest.fixture
def call(api_client, data_fixture, user):
    """
    Calls the API like the editor does.
    """

    token = data_fixture.generate_token(user)

    def call(method, name, data=None, **kwargs):
        response = getattr(api_client, method)(
            reverse(f"api:builder:workflow_action:{name}", kwargs=kwargs),
            data,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
            HTTP_CLIENTSESSIONID=SESSION,
        )
        assert response.status_code in (200, 204), response.json()
        return response.json() if response.status_code == 200 else None

    return call


@pytest.fixture
def create(call, page, button):
    def create(type):
        return call(
            "post",
            "list",
            {"type": type, "event": "click", "element_id": button.id},
            page_id=page.id,
        )["id"]

    return create


def reload(workflow_action_id):
    return BuilderWorkflowActionHandler().get_workflow_action(workflow_action_id)


def get_ids(page):
    return list(
        BuilderWorkflowAction.objects.filter(page=page).values_list("id", flat=True)
    )


@pytest.mark.django_db
def test_undo_redo_create_and_delete_workflow_action(user, page, call, create):
    first, second = create("notification"), create("open_page")

    call("delete", "item", workflow_action_id=first)
    assert get_ids(page) == [second]
    with pytest.raises(WorkflowActionDoesNotExist):
        reload(first)

    undo(user, page)
    assert get_ids(page) == [first, second]
    undo(user, page)
    assert get_ids(page) == [first]
    redo(user, page)
    assert get_ids(page) == [first, second]
    redo(user, page)
    assert get_ids(page) == [second]

    TrashHandler.restore_item(user, "builder_workflow_action", first)
    assert get_ids(page) == [first, second]


@pytest.mark.django_db
def test_undo_redo_update_workflow_action(data_fixture, user, page, call, create):
    target = data_fixture.create_builder_page(builder=page.builder)
    id = create("open_page")
    call(
        "patch",
        "item",
        {"navigation_type": "page", "navigate_to_page_id": target.id},
        workflow_action_id=id,
    )
    call("patch", "item", {"target": "blank"}, workflow_action_id=id)
    # Nothing to undo when nothing changed.
    call("patch", "item", {"target": "blank"}, workflow_action_id=id)

    undo(user, page)
    assert reload(id).target == "self"
    assert reload(id).navigate_to_page_id == target.id
    undo(user, page)
    assert reload(id).navigate_to_page_id is None
    redo(user, page)
    assert reload(id).navigate_to_page_id == target.id

    undo(user, page)
    target.delete()
    redo(user, page)
    assert reload(id).navigate_to_page_id is None


@pytest.mark.django_db
def test_undo_update_brings_the_field_mappings_back(
    data_fixture, user, page, call, create
):
    database = data_fixture.create_database_application(
        user=user, workspace=page.builder.workspace
    )
    table, other_table = [
        data_fixture.create_database_table(user=user, database=database)
        for _ in range(2)
    ]
    field = data_fixture.create_text_field(table=table)
    gone = data_fixture.create_text_field(table=table)
    integration = data_fixture.create_local_jadawel_integration(
        application=page.builder, user=user, authorized_user=user
    )
    id = create("create_row")
    call(
        "patch",
        "item",
        {
            "service": {
                "type": "local_jadawel_upsert_row",
                "table_id": table.id,
                "integration_id": integration.id,
                "field_mappings": [
                    {"field_id": item.id, "value": {"formula": "'a'"}, "enabled": True}
                    for item in [field, gone]
                ],
            }
        },
        workflow_action_id=id,
    )
    call(
        "patch",
        "item",
        {
            "service": {
                "type": "local_jadawel_upsert_row",
                "table_id": other_table.id,
                "field_mappings": [],
            }
        },
        workflow_action_id=id,
    )
    gone.delete()

    undo(user, page)

    service = reload(id).service.specific
    assert service.table_id == table.id
    [mapping] = service.field_mappings.all()
    assert mapping.field_id == field.id
    assert mapping.value["formula"] == "'a'"


@pytest.mark.django_db
def test_undo_type_change_brings_the_same_action_back(user, page, call, create):
    first, id, last = create("notification"), create("notification"), create("logout")
    call("patch", "item", {"title": {"formula": "'Hi'"}}, workflow_action_id=id)

    new_id = call("patch", "item", {"type": "http_request"}, workflow_action_id=id)[
        "id"
    ]
    assert get_ids(page) == [first, new_id, last]
    # The replaced one doesn't show up in the trash of the user.
    assert not TrashHandler.get_trash_contents(
        user, page.builder.workspace_id, page.builder_id
    ).exists()

    undo(user, page)
    # The id is the same, so that the formulas of later actions still find it.
    assert get_ids(page) == [first, id, last]
    assert reload(id).title["formula"] == "'Hi'"

    redo(user, page)
    assert get_ids(page) == [first, new_id, last]
    assert reload(new_id).get_type().type == "http_request"

    undo(user, page)
    undo(user, page)
    assert reload(id).title["formula"] == ""


@pytest.mark.django_db
def test_typed_secrets_are_not_readable_in_the_action_log(user, page, call, create):
    id = create("http_request")

    def configure(token):
        call(
            "patch",
            "item",
            {
                "service": {
                    "type": "http_request",
                    "headers": [
                        {"key": "Authorization", "value": {"formula": f"'{token}'"}},
                        {
                            "key": "X-Page",
                            "value": {"formula": "get('page_parameter.id')"},
                        },
                    ],
                    "body_type": "raw",
                    "body_content": {"formula": f"'body {token}'"},
                }
            },
            workflow_action_id=id,
        )

    def get_log():
        return json.dumps(list(Action.objects.values_list("params", flat=True)))

    configure("hunter2")
    configure("hunter3")

    assert "hunter" not in get_log()
    assert "Authorization" in get_log()
    # What only points at data is not a secret.
    assert "page_parameter.id" in get_log()

    undo(user, page)
    service = reload(id).service.specific
    assert [header.value["formula"] for header in service.headers.all()] == [
        "'hunter2'",
        "get('page_parameter.id')",
    ]
    assert service.body_content["formula"] == "'body hunter2'"

    redo(user, page)
    assert reload(id).service.specific.body_content["formula"] == "'body hunter3'"
    assert "hunter" not in get_log()


@pytest.mark.django_db
def test_secrets_sealed_under_another_key_come_back_empty(
    user, page, call, create, settings
):
    id = create("http_request")
    for token in ["hunter2", "hunter3"]:
        call(
            "patch",
            "item",
            {
                "service": {
                    "type": "http_request",
                    "headers": [{"key": "Token", "value": {"formula": f"'{token}'"}}],
                }
            },
            workflow_action_id=id,
        )

    settings.SECRET_KEY = "another-key"
    undo(user, page)

    [header] = reload(id).service.specific.headers.all()
    assert header.key == "Token"
    assert header.value["formula"] == ""


@pytest.mark.django_db
def test_undo_redo_order_workflow_actions(user, page, button, call, create):
    a, b, c = create("notification"), create("notification"), create("notification")

    call(
        "post",
        "order",
        {"workflow_action_ids": [c, a, b], "element_id": button.id},
        page_id=page.id,
    )
    assert get_ids(page) == [c, a, b]
    # One that is deleted in between keeps its place.
    BuilderWorkflowActionService().delete_workflow_action(user, reload(b))

    undo(user, page)
    assert get_ids(page) == [a, c]
    redo(user, page)
    assert get_ids(page) == [c, a]


@pytest.mark.django_db
def test_undo_checks_the_permissions_again(user, page, call, create):
    id = create("notification")
    new_id = call("patch", "item", {"type": "logout"}, workflow_action_id=id)["id"]
    remove_from_workspace(user, page.builder.workspace)

    undo_fails(user, page)

    assert get_ids(page) == [new_id]


@pytest.mark.django_db(transaction=True)
def test_emptying_the_trash_removes_the_service_too(user, page, call, create):
    id = create("http_request")
    assert Service.objects_and_trash.count() == 1
    call("delete", "item", workflow_action_id=id)

    TrashEntry.objects.update(should_be_permanently_deleted=True)
    TrashHandler.permanently_delete_marked_trash()

    assert not BuilderWorkflowAction.objects_and_trash.exists()
    assert not Service.objects_and_trash.exists()


@pytest.mark.django_db(transaction=True)
@patch(BROADCAST)
def test_undo_reaches_every_client(mock_broadcast, user, page, button, call, create):
    def get_events():
        events = [item[0][4:6] for item in mock_broadcast.delay.call_args_list]
        mock_broadcast.reset_mock()
        return events

    id, other_id = create("notification"), create("notification")
    get_events()

    new_id = call("patch", "item", {"type": "logout"}, workflow_action_id=id)["id"]
    deleted, created = [payload for payload, _ in get_events()]
    assert deleted["workflow_action_id"] == id
    assert created["workflow_action"]["id"] == new_id

    undo(user, page)
    (deleted, socket_id), (created, other_socket_id) = get_events()
    assert deleted["type"] == "workflow_action_deleted"
    assert deleted["workflow_action_id"] == new_id
    assert created["type"] == "workflow_action_created"
    assert created["workflow_action"]["id"] == id
    assert socket_id is None and other_socket_id is None

    call(
        "post",
        "order",
        {"workflow_action_ids": [other_id, id], "element_id": button.id},
        page_id=page.id,
    )
    [(reordered, _)] = get_events()
    assert reordered == {
        "type": "workflow_actions_reordered",
        "page_id": page.id,
        "element_id": button.id,
        "order": [other_id, id],
    }
