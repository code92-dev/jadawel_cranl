import json
from unittest.mock import patch

from django.urls import reverse

import pytest

from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.domains.handler import DomainHandler
from jadawel.contrib.builder.pages.service import PageService
from jadawel.contrib.integrations.core.models import SMTPIntegration
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.models import Action
from jadawel.core.action.signals import action_done
from jadawel.core.handler import CoreHandler
from jadawel.core.integrations.actions import MoveIntegrationActionType
from jadawel.core.integrations.handler import IntegrationHandler
from jadawel.core.integrations.models import Integration
from jadawel.core.integrations.registries import integration_type_registry
from jadawel.core.services.handler import ServiceHandler
from jadawel.core.trash.handler import TrashHandler

from .helpers import SESSION, get_scopes, redo, remove_from_workspace, undo, undo_fails

BROADCAST = "jadawel.core.integrations.ws.signals.broadcast_to_permitted_users"


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def page(data_fixture, user):
    return data_fixture.create_builder_page(user=user)


@pytest.fixture
def api(api_client, data_fixture, user):
    token = data_fixture.generate_token(user)

    def api(method, name, data=None, status=(200, 204), **kwargs):
        response = getattr(api_client, method)(
            reverse(f"api:{name}", kwargs=kwargs),
            data,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
            HTTP_CLIENTSESSIONID=SESSION,
        )
        assert response.status_code in status, response.content
        return response.json() if response.content else None

    return api


@pytest.fixture
def create(api, page):
    def create(name, type="local_jadawel", **values):
        return api(
            "post",
            "integrations:list",
            {"type": type, "name": name, **values},
            application_id=page.builder_id,
        )["id"]

    return create


@pytest.fixture
def service_of(data_fixture, user, page):
    """
    A data source that reads a table with an integration.
    """

    def service_of(integration_id):
        table, _, _ = data_fixture.build_table(
            user=user,
            database=data_fixture.create_database_application(
                workspace=page.builder.workspace
            ),
            columns=[("Name", "text")],
            rows=[["a"]],
        )
        return data_fixture.create_builder_local_jadawel_list_rows_data_source(
            page=page,
            integration=IntegrationHandler().get_integration(integration_id),
            table=table,
        )

    return service_of


def get_names(page):
    integrations = Integration.objects.filter(application_id=page.builder_id)
    return list(integrations.values_list("name", flat=True))


@pytest.mark.django_db
def test_undo_redo_create(page, user, create):
    create("A")

    undo(user, page)
    assert get_names(page) == []

    redo(user, page)
    assert get_names(page) == ["A"]


@pytest.mark.django_db
def test_undo_redo_delete_keeps_the_order(page, user, api, create):
    create("A")
    id = create("B")
    create("C")
    api("delete", "integrations:item", integration_id=id)
    assert get_names(page) == ["A", "C"]

    undo(user, page)
    assert get_names(page) == ["A", "B", "C"]

    redo(user, page)
    assert get_names(page) == ["A", "C"]


@pytest.mark.django_db
def test_undo_redo_move(page, user, api, create):
    first = create("A")
    create("B")
    last = create("C")
    api("patch", "integrations:move", {"before_id": first}, integration_id=last)
    assert get_names(page) == ["C", "A", "B"]

    undo(user, page)
    assert get_names(page) == ["A", "B", "C"]

    redo(user, page)
    assert get_names(page) == ["C", "A", "B"]


@pytest.mark.django_db
def test_move_goes_to_the_end_if_the_next_one_is_gone(page, user, api, create):
    first = create("A")
    second = create("B")
    create("C")
    api("patch", "integrations:move", {"before_id": None}, integration_id=first)
    IntegrationHandler().get_integration(second).delete()

    undo(user, page)

    assert get_names(page) == ["C", "A"]
    assert MoveIntegrationActionType.type == Action.objects.latest("id").type


@pytest.mark.django_db
def test_undo_redo_rename_leaves_the_connection_alone(
    data_fixture, page, user, api, create
):
    id = create("Tables")
    api("patch", "integrations:item", {"name": "New"}, integration_id=id)
    # Somebody else has the integration read the data on their behalf.
    colleague = data_fixture.create_user(workspace=page.builder.workspace)
    IntegrationHandler().get_integration(id).__class__.objects.filter(id=id).update(
        authorized_user=colleague
    )

    undo(user, page)
    integration = IntegrationHandler().get_integration(id)
    assert integration.name == "Tables"
    assert integration.authorized_user == colleague

    redo(user, page)
    integration = IntegrationHandler().get_integration(id)
    assert integration.name == "New"
    assert integration.authorized_user == colleague


@pytest.mark.django_db
def test_secrets_never_reach_the_action_log(page, user, api, create):
    received = []

    def receiver(sender, action_type, action_params, **kwargs):
        received.append((action_type.type, action_params))

    action_done.connect(receiver)
    try:
        settings = {
            "host": "smtp.first.example",
            "port": 587,
            "use_tls": True,
            "username": "first-user",
            "password": "first-s3cret",
        }
        id = create("Mail", type="smtp", **settings)
        change = {
            **settings,
            "name": "Renamed",
            "host": "smtp.second.example",
            "username": "second-user",
            "password": "second-s3cret",
        }
        api("patch", "integrations:item", change, integration_id=id)
        change["password"] = "third"
        api("patch", "integrations:item", change, integration_id=id)
        api("delete", "integrations:item", integration_id=id)
        undo(user, page)
        undo(user, page)
    finally:
        action_done.disconnect(receiver)

    # The rename is undone, and the connection still works like it was left.
    integration = SMTPIntegration.objects.get(id=id)
    assert integration.name == "Mail"
    assert integration.host == "smtp.second.example"
    assert integration.password == "third"

    logged = json.dumps([a.params for a in Action.objects.all()] + received)
    for secret in ("s3cret", "third", "example", "-user"):
        assert secret not in logged
    # The change of only the password is logged, without anything to undo.
    updates = [params for type, params in received if type == "update_integration"]
    assert updates[1]["original_values"] == updates[1]["new_values"] == {}
    assert Action.objects.filter(type="update_integration").count() == 1


@pytest.mark.django_db
def test_every_integration_type_only_logs_its_name():
    """
    A new type with a setting that is fine to log has to be added here on purpose.
    """

    for integration_type in integration_type_registry.get_all():
        excluded = integration_type.get_action_log_excluded_fields()
        assert set(integration_type.allowed_fields) - excluded == set()


@pytest.mark.django_db
def test_nothing_to_undo_if_nothing_changed(page, user, api, create):
    id = create("Tables")
    api("patch", "integrations:item", {"name": "Tables"}, integration_id=id)

    assert not Action.objects.filter(type="update_integration").exists()


@pytest.mark.django_db
def test_undo_checks_the_permissions_again(page, user, api, create):
    id = create("Tables")
    api("delete", "integrations:item", integration_id=id)
    remove_from_workspace(user, page.builder.workspace)

    undo_fails(user, page)

    assert get_names(page) == []


@pytest.mark.django_db
def test_undo_rename_checks_the_permissions_again(page, user, api, create):
    id = create("Tables")
    api("patch", "integrations:item", {"name": "New"}, integration_id=id)
    remove_from_workspace(user, page.builder.workspace)

    undo_fails(user, page)

    assert get_names(page) == ["New"]


@pytest.mark.django_db
def test_undo_leaves_other_sessions_alone(page, user, create):
    create("Tables")

    assert ActionHandler.undo(user, get_scopes(page), "another-session") == []
    assert get_names(page) == ["Tables"]


@pytest.mark.django_db
def test_somebody_else_cannot_restore_it(data_fixture, api_client, page, api, create):
    id = create("Tables")
    api("delete", "integrations:item", integration_id=id)
    _, token = data_fixture.create_user_and_token()

    response = api_client.patch(
        reverse("api:trash:restore"),
        {"trash_item_type": "integration", "trash_item_id": id},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {token}",
    )

    assert response.status_code in (400, 401, 403, 404)
    assert get_names(page) == []


@pytest.mark.django_db
def test_trash_shows_it_and_restores_it(page, api, create):
    id = create("Tables")
    api("delete", "integrations:item", integration_id=id)

    contents = api(
        "get",
        "trash:contents",
        workspace_id=page.builder.workspace_id,
    )["results"]
    assert [(c["trash_item_type"], c["name"]) for c in contents] == [
        ("integration", "Tables")
    ]

    api(
        "patch",
        "trash:restore",
        {"trash_item_type": "integration", "trash_item_id": id},
    )
    assert get_names(page) == ["Tables"]


@pytest.mark.django_db
def test_services_wait_for_a_trashed_integration(page, user, api, create, service_of):
    id = create("Tables")
    data_source = service_of(id)

    def dispatch(status):
        return api(
            "post",
            "builder:data_source:dispatch",
            {"metadata": "{}"},
            status=status,
            data_source_id=data_source.id,
        )

    assert len(dispatch([200])["results"]) == 1

    api("delete", "integrations:item", integration_id=id)
    error = dispatch([400])
    assert "results" not in error
    assert error["error"] == "ERROR_SERVICE_IMPROPERLY_CONFIGURED"

    # The editor still loads, and other changes don't drop the link.
    [listed] = api("get", "builder:data_source:list", page_id=page.id)
    assert listed["integration_id"] == id
    api(
        "patch",
        "builder:data_source:item",
        {"search_query": "'a'"},
        data_source_id=data_source.id,
    )
    undo(user, page)
    undo(user, page)
    assert len(dispatch([200])["results"]) == 1


@pytest.mark.django_db
def test_type_of_a_data_source_with_a_trashed_integration_can_change(
    page, api, create, service_of
):
    id = create("Tables")
    data_source = service_of(id)
    api("delete", "integrations:item", integration_id=id)

    api(
        "patch",
        "builder:data_source:item",
        {"type": "local_jadawel_get_row"},
        data_source_id=data_source.id,
    )

    service = DataSource.objects.get(id=data_source.id).service
    assert service.specific.get_type().type == "local_jadawel_get_row"
    assert service.integration_id is None


@pytest.mark.django_db
def test_integration_of_another_application_is_refused_while_the_own_is_trashed(
    data_fixture, user, page, api, create, service_of
):
    id = create("Tables")
    data_source = service_of(id)
    other = data_fixture.create_local_jadawel_integration(user=user)
    api("delete", "integrations:item", integration_id=id)

    api(
        "patch",
        "builder:data_source:item",
        {"integration_id": other.id},
        status=[400],
        data_source_id=data_source.id,
    )


@pytest.mark.django_db
def test_trashed_integration_is_not_published_or_duplicated(
    data_fixture, page, user, api, create, service_of
):
    id = create("Tables")
    service_of(id)
    api("delete", "integrations:item", integration_id=id)

    domain = data_fixture.create_builder_custom_domain(builder=page.builder)
    DomainHandler().publish(domain)
    domain.refresh_from_db()
    duplicate = CoreHandler().duplicate_application(user, page.builder)

    for application in (domain.published_to, duplicate):
        assert not Integration.objects_and_trash.filter(
            application_id=application.id
        ).exists()
        [data_source] = DataSource.objects.filter(page__builder_id=application.id)
        assert data_source.service.integration_id is None


@pytest.mark.django_db
def test_duplicated_page_keeps_the_integration_unless_it_is_trashed(
    page, user, api, create, service_of
):
    id = create("Tables")
    service_of(id)

    copy = PageService().duplicate_page(user, page)
    assert copy.datasource_set.get().service.integration_id == id

    api("delete", "integrations:item", integration_id=id)
    copy = PageService().duplicate_page(user, page)
    assert copy.datasource_set.get().service.integration_id is None


@pytest.mark.django_db
def test_published_app_keeps_its_own_integration(
    data_fixture, page, api, create, service_of
):
    id = create("Tables")
    service_of(id)
    domain = data_fixture.create_builder_custom_domain(builder=page.builder)
    DomainHandler().publish(domain)
    domain.refresh_from_db()

    api("delete", "integrations:item", integration_id=id)

    [data_source] = DataSource.objects.filter(page__builder=domain.published_to)
    service = ServiceHandler().get_service(data_source.service_id)
    assert service.integration is not None
    assert not service.integration.trashed


@pytest.mark.django_db
def test_services_are_listed_with_a_trashed_integration(page, api, create, service_of):
    id = create("Tables")
    data_source = service_of(id)
    api("delete", "integrations:item", integration_id=id)

    [service] = ServiceHandler().get_services()
    assert service.integration_id == id
    assert service.integration is None
    service.save()
    data_source.service.refresh_from_db()
    assert data_source.service.integration_id == id


@pytest.mark.django_db
def test_permanently_deleted(page, api, create, service_of):
    id = create("Tables")
    data_source = service_of(id)
    api("delete", "integrations:item", integration_id=id)

    TrashHandler.empty(
        page.builder.workspace.users.first(), page.builder.workspace_id, None
    )
    TrashHandler.permanently_delete_marked_trash()

    assert not Integration.objects_and_trash.filter(id=id).exists()
    data_source.service.refresh_from_db()
    assert data_source.service.integration_id is None


@pytest.mark.django_db(transaction=True)
@patch(BROADCAST)
def test_changes_reach_other_clients_without_secrets(
    mock_broadcast, page, user, api, create
):
    def last():
        args = mock_broadcast.delay.call_args[0]
        return args[4], args[5]

    settings = {"host": "h", "port": 1, "use_tls": False}
    id = create("Mail", type="smtp", password="s3cret", **settings)
    other = create("Tables")
    api("patch", "integrations:item", {"name": "New", **settings}, integration_id=id)
    assert last()[0]["type"] == "integration_updated"

    undo(user, page)
    payload, web_socket_id = last()
    assert payload["type"] == "integration_updated"
    assert payload["integration"]["name"] == "Mail"
    assert payload["integration"]["has_password"] is True
    assert web_socket_id is None

    api("patch", "integrations:move", {"before_id": id}, integration_id=other)
    payload = last()[0]
    assert (payload["type"], payload["integration_id"], payload["before_id"]) == (
        "integration_moved",
        other,
        id,
    )

    api("delete", "integrations:item", integration_id=id)
    payload = last()[0]
    assert (payload["type"], payload["application_id"], payload["integration_id"]) == (
        "integration_deleted",
        page.builder_id,
        id,
    )

    undo(user, page)
    payload = last()[0]
    assert (payload["type"], payload["before_id"]) == ("integration_created", None)
    assert "s3cret" not in str(mock_broadcast.delay.call_args_list)
