from unittest.mock import patch

from django.urls import reverse

import pytest

from jadawel.contrib.builder.data_sources.actions import MoveDataSourceActionType
from jadawel.contrib.builder.data_sources.exceptions import DataSourceDoesNotExist
from jadawel.contrib.builder.data_sources.handler import DataSourceHandler
from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.pages.service import PageService
from jadawel.core.action.handler import ActionHandler
from jadawel.core.services.models import Service
from jadawel.core.trash.exceptions import CannotRestoreChildBeforeParent
from jadawel.core.trash.handler import TrashHandler

from .helpers import SESSION, get_scopes, redo, remove_from_workspace, undo, undo_fails


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def page(data_fixture, user):
    return data_fixture.create_builder_page(user=user)


@pytest.fixture
def integration(data_fixture, user, page):
    return data_fixture.create_local_jadawel_integration(
        application=page.builder, user=user, authorized_user=user
    )


@pytest.fixture
def tables(data_fixture, user, page):
    """
    Two tables of the workspace, each with a text field.
    """

    database = data_fixture.create_database_application(
        user=user, workspace=page.builder.workspace
    )
    tables = []
    for _ in range(2):
        table = data_fixture.create_database_table(user=user, database=database)
        tables.append((table, data_fixture.create_text_field(table=table)))
    return tables


@pytest.fixture
def call(api_client, data_fixture, user):
    """
    Calls the API like the editor does.
    """

    token = data_fixture.generate_token(user)

    def call(method, name, data=None, **kwargs):
        response = getattr(api_client, method)(
            reverse(f"api:builder:data_source:{name}", kwargs=kwargs),
            data,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
            HTTP_CLIENTSESSIONID=SESSION,
        )
        assert response.status_code in (200, 204), response.json()
        return response.json() if response.status_code == 200 else None

    return call


@pytest.fixture
def configure(call, integration):
    """
    Chooses the type and the table of a data source. The form sends the type first.
    """

    def configure(data_source_id, table, type="local_jadawel_list_rows", **values):
        call("patch", "item", {"type": type}, data_source_id=data_source_id)
        call(
            "patch",
            "item",
            {"integration_id": integration.id, "table_id": table.id, **values},
            data_source_id=data_source_id,
        )

    return configure


def reload(data_source_id):
    return DataSourceHandler().get_data_source(data_source_id)


def get_names(page):
    return list(DataSource.objects.filter(page=page).values_list("name", flat=True))


@pytest.mark.django_db
def test_undo_redo_create_and_delete_data_source(user, page, call):
    first = call("post", "list", {"name": "A"}, page_id=page.id)
    second = call("post", "list", {"name": "B"}, page_id=page.id)

    call("delete", "item", data_source_id=first["id"])
    assert get_names(page) == ["B"]
    with pytest.raises(DataSourceDoesNotExist):
        reload(first["id"])

    undo(user, page)
    assert get_names(page) == ["A", "B"]

    undo(user, page)
    assert get_names(page) == ["A"]

    redo(user, page)
    assert get_names(page) == ["A", "B"]
    redo(user, page)
    assert get_names(page) == ["B"]
    assert reload(second["id"]).name == "B"


@pytest.mark.django_db
def test_restore_data_source_with_a_taken_name(user, page, call):
    data_source = call("post", "list", {"name": "A"}, page_id=page.id)
    call("delete", "item", data_source_id=data_source["id"])
    call("post", "list", {"name": "A"}, page_id=page.id)

    TrashHandler.restore_item(user, "builder_data_source", data_source["id"])

    assert get_names(page) == ["A 2", "A"]


@pytest.mark.django_db
def test_data_source_is_restored_after_its_page(user, page, call):
    data_source = call("post", "list", {"name": "A"}, page_id=page.id)
    call("delete", "item", data_source_id=data_source["id"])
    PageService().delete_page(user, page)

    with pytest.raises(CannotRestoreChildBeforeParent):
        TrashHandler.restore_item(user, "builder_data_source", data_source["id"])

    TrashHandler.restore_item(user, "builder_page", page.id)
    assert get_names(page) == []
    TrashHandler.restore_item(user, "builder_data_source", data_source["id"])
    assert get_names(page) == ["A"]


@pytest.mark.django_db
def test_emptying_the_trash_removes_the_service_too(
    data_fixture, user, page, integration, tables
):
    data_source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=page, integration=integration, table=tables[0][0]
    )
    TrashHandler.trash(user, page.builder.workspace, page.builder, data_source)
    assert Service.objects.filter(id=data_source.service_id).exists()

    TrashHandler.empty(user, page.builder.workspace_id, page.builder_id)
    TrashHandler.permanently_delete_marked_trash()

    assert not DataSource.objects_and_trash.filter(id=data_source.id).exists()
    assert not Service.objects_and_trash.filter(id=data_source.service_id).exists()


@pytest.mark.django_db
def test_undo_table_change_restores_filters_and_sorts(
    user, page, call, configure, tables
):
    (table, field), (other_table, _other_field) = tables
    id = call("post", "list", {"name": "A"}, page_id=page.id)["id"]
    configure(id, table)
    call(
        "patch",
        "item",
        {
            "filters": [
                {
                    "field": field.id,
                    "type": "equal",
                    "value": {"formula": "secret", "mode": "raw"},
                    "value_is_formula": False,
                }
            ],
            "sortings": [{"field": field.id, "order_by": "DESC"}],
        },
        data_source_id=id,
    )
    call("patch", "item", {"table_id": other_table.id}, data_source_id=id)
    service = reload(id).service.specific
    assert service.table_id == other_table.id
    assert service.service_filters.count() == 0

    undo(user, page)

    service = reload(id).service.specific
    assert service.table_id == table.id
    [service_filter] = service.service_filters.all()
    assert (service_filter.field_id, service_filter.type) == (field.id, "equal")
    assert service_filter.value["formula"] == "secret"
    [sort] = service.service_sorts.all()
    assert (sort.field_id, sort.order_by) == (field.id, "DESC")

    redo(user, page)
    service = reload(id).service.specific
    assert service.table_id == other_table.id
    assert service.service_filters.count() == 0

    # The other table, the filters, the table and the type.
    undo(user, page)
    undo(user, page)
    assert reload(id).service.specific.service_filters.count() == 0
    undo(user, page)
    assert reload(id).service.specific.table_id is None
    undo(user, page)
    assert reload(id).service is None
    redo(user, page)
    redo(user, page)
    assert reload(id).service.specific.table_id == table.id


@pytest.mark.django_db
def test_undo_type_change_brings_the_configuration_back(
    user, page, call, configure, integration, tables
):
    (table, field), _ = tables
    id = call("post", "list", {"name": "A"}, page_id=page.id)["id"]
    configure(id, table, default_result_count=7)
    call(
        "patch",
        "item",
        {"sortings": [{"field": field.id, "order_by": "ASC"}]},
        data_source_id=id,
    )
    call("patch", "item", {"type": "local_jadawel_get_row"}, data_source_id=id)
    assert reload(id).service.specific.get_type().type == "local_jadawel_get_row"

    undo(user, page)

    service = reload(id).service.specific
    assert service.get_type().type == "local_jadawel_list_rows"
    assert service.table_id == table.id
    assert service.integration_id == integration.id
    assert service.default_result_count == 7
    assert service.service_sorts.count() == 1

    redo(user, page)
    assert reload(id).service.specific.get_type().type == "local_jadawel_get_row"
    assert Service.objects_and_trash.count() == 1


@pytest.mark.django_db
def test_undo_leaves_the_changes_of_others_alone(
    data_fixture, user, page, call, configure, tables
):
    (table, _), _ = tables
    id = call("post", "list", {"name": "A"}, page_id=page.id)["id"]
    configure(id, table)
    call("patch", "item", {"default_result_count": 5}, data_source_id=id)

    DataSource.objects.filter(id=id).update(name="Renamed by a colleague")
    undo(user, page)

    data_source = reload(id)
    assert data_source.name == "Renamed by a colleague"
    assert data_source.service.specific.default_result_count != 5
    assert data_source.service.specific.table_id == table.id

    colleague = data_fixture.create_user(
        workspace=page.builder.workspace, session_id="another-session"
    )
    assert ActionHandler.undo(colleague, get_scopes(page), "another-session") == []


@pytest.mark.django_db
def test_undo_move_to_the_shared_page(user, page, call):
    ids = [
        call("post", "list", {"name": name}, page_id=page.id)["id"] for name in "ABC"
    ]
    shared_page = page.builder.shared_page

    call("patch", "item", {"page_id": shared_page.id}, data_source_id=ids[1])
    assert get_names(page) == ["A", "C"]
    assert get_names(shared_page) == ["B"]

    undo(user, page)
    assert get_names(page) == ["A", "B", "C"]
    assert get_names(shared_page) == []

    redo(user, page)
    assert get_names(shared_page) == ["B"]


@pytest.mark.django_db
def test_undo_redo_move_data_source(data_fixture, user, page):
    a, b, c = [
        data_fixture.create_builder_data_source(page=page, name=name) for name in "ABC"
    ]

    MoveDataSourceActionType.do(user, c, before=a)
    assert get_names(page) == ["C", "A", "B"]
    undo(user, page)
    assert get_names(page) == ["A", "B", "C"]
    redo(user, page)
    assert get_names(page) == ["C", "A", "B"]


@pytest.mark.django_db
def test_undo_checks_the_permissions_again(user, page, call):
    data_source = call("post", "list", {"name": "A"}, page_id=page.id)
    call("delete", "item", data_source_id=data_source["id"])
    remove_from_workspace(user, page.builder.workspace)

    undo_fails(user, page)

    assert get_names(page) == []


@pytest.mark.django_db
def test_undo_does_not_bring_back_a_table_out_of_reach(
    data_fixture, user, page, call, configure, tables
):
    (table, _), (other_table, _) = tables
    id = call("post", "list", {"name": "A"}, page_id=page.id)["id"]
    configure(id, table)
    call("patch", "item", {"table_id": other_table.id}, data_source_id=id)
    database = table.database
    database.workspace = data_fixture.create_workspace()
    database.save()

    undo_fails(user, page)

    assert reload(id).service.specific.table_id == other_table.id


@pytest.mark.django_db(transaction=True)
@patch("jadawel.contrib.builder.ws.data_sources.signals.broadcast_to_permitted_users")
def test_undo_reaches_every_client(mock_broadcast, user, page, call):
    id = call("post", "list", {"name": "A"}, page_id=page.id)["id"]
    call("post", "list", {"name": "B"}, page_id=page.id)
    call("patch", "item", {"name": "Renamed"}, data_source_id=id)

    undo(user, page)
    payload, web_socket_id = mock_broadcast.delay.call_args[0][4:6]
    assert payload["type"] == "data_source_updated"
    assert payload["data_source"]["name"] == "A"
    assert web_socket_id is None

    call("delete", "item", data_source_id=id)
    payload = mock_broadcast.delay.call_args[0][4]
    assert payload["type"] == "data_source_deleted"

    undo(user, page)
    payload = mock_broadcast.delay.call_args[0][4]
    assert payload["type"] == "data_source_created"
    assert payload["data_source"]["id"] == id
    assert payload["before_id"] is not None
