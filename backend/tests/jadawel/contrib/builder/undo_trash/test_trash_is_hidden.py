"""
A trashed page, element, data source or workflow action must not show or expose
anything: the fields it uses may not be public anymore.
"""

from django.contrib.auth.models import AnonymousUser
from django.urls import reverse

import pytest

from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.domains.handler import DomainHandler
from jadawel.contrib.builder.elements.models import Element, TableElement
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.handler import BuilderHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.pages.service import PageService
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.core.handler import CoreHandler
from jadawel.core.registries import ImportExportConfig, application_type_registry
from jadawel.core.trash.handler import TrashHandler


@pytest.fixture
def app(data_fixture):
    """
    An application with a table that exposes a secret field, nested in a column.
    """

    class App:
        pass

    app = App()
    app.user, app.token = data_fixture.create_user_and_token()
    app.workspace = data_fixture.create_workspace(user=app.user)
    app.table, fields, _ = data_fixture.build_table(
        user=app.user,
        columns=[("Name", "text"), ("Secret", "text")],
        rows=[["a", "s3cret"]],
    )
    app.table.database.workspace = app.workspace
    app.table.database.save()
    app.name_field, app.secret_field = fields
    app.builder = data_fixture.create_builder_application(
        user=app.user, workspace=app.workspace
    )
    app.integration = data_fixture.create_local_jadawel_integration(
        user=app.user, application=app.builder, authorized_user=app.user
    )
    app.page = data_fixture.create_builder_page(
        builder=app.builder, name="Home", path="/home"
    )
    app.other_page = data_fixture.create_builder_page(
        builder=app.builder, name="Other", path="/other"
    )
    app.data_source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=app.page, integration=app.integration, table=app.table, name="People"
    )
    app.container = data_fixture.create_builder_column_element(
        page=app.page, column_amount=2
    )
    app.element = data_fixture.create_builder_table_element(
        page=app.page,
        parent_element=app.container,
        place_in_container="1",
        data_source=app.data_source,
        fields=[
            {
                "name": "Secret",
                "type": "text",
                "config": {
                    "value": f"get('current_record.field_{app.secret_field.id}')"
                },
            },
        ],
    )
    return app


def get_public_fields(app, builder=None):
    properties = BuilderHandler().get_builder_public_properties(
        AnonymousUser(), builder or app.builder
    )
    return {
        name
        for services in properties.values()
        for names in services.values()
        for name in names
    }


def publish(data_fixture, app):
    domain = data_fixture.create_builder_custom_domain(builder=app.builder)
    DomainHandler().publish(domain)
    domain.refresh_from_db()
    return domain.published_to


def trash_page(app):
    PageService().delete_page(app.user, app.page)


def trash_element(app):
    ElementService().delete_element(app.user, app.element)


def trash_container(app):
    ElementService().delete_element(app.user, app.container)


def trash_data_source(app):
    TrashHandler.trash(app.user, app.workspace, app.builder, app.data_source)


TRASH = [trash_page, trash_element, trash_container]
TRASH_ALL = [*TRASH, pytest.param(trash_data_source, id="trash_data_source")]


@pytest.mark.django_db
@pytest.mark.parametrize("trash", TRASH_ALL)
def test_trashed_things_expose_no_fields(data_fixture, app, trash):
    secret = f"field_{app.secret_field.id}"
    # This fills the cache too, which trashing must empty.
    assert secret in get_public_fields(app)

    trash(app)

    assert secret not in get_public_fields(app)
    published = publish(data_fixture, app)
    assert secret not in get_public_fields(app, published)


@pytest.mark.django_db
@pytest.mark.parametrize("trash", TRASH_ALL)
def test_restored_things_expose_their_fields_again(data_fixture, app, trash):
    trash(app)
    get_public_fields(app)

    entry = app.workspace.trashentry_set.get()
    TrashHandler.restore_item(app.user, entry.trash_item_type, entry.trash_item_id)

    assert f"field_{app.secret_field.id}" in get_public_fields(app)


@pytest.mark.django_db
def test_visitors_of_a_published_app_do_not_get_trashed_things(
    data_fixture, api_client, app
):
    trash_container(app)
    trash_data_source(app)
    published = publish(data_fixture, app)
    page = published.page_set.get(name="Home")

    elements = api_client.get(
        reverse("api:builder:domains:list_elements", kwargs={"page_id": page.id})
    ).json()
    data_sources = api_client.get(
        reverse("api:builder:domains:list_data_sources", kwargs={"page_id": page.id})
    ).json()

    assert elements == []
    assert data_sources == []


@pytest.mark.django_db
def test_visitors_of_a_published_app_do_not_get_trashed_pages(
    data_fixture, api_client, app
):
    trash_page(app)
    published = publish(data_fixture, app)

    assert [
        page.name for page in published.page_set.exclude(shared=True).order_by("id")
    ] == ["Other"]
    assert Element.objects_and_trash.filter(page__builder=published).count() == 0
    assert DataSource.objects_and_trash.filter(page__builder=published).count() == 0


@pytest.mark.django_db
def test_data_source_of_a_trashed_page_cannot_be_dispatched(api_client, app):
    url = reverse(
        "api:builder:data_source:dispatch",
        kwargs={"data_source_id": app.data_source.id},
    )
    headers = {"HTTP_AUTHORIZATION": f"JWT {app.token}"}
    body = {"metadata": "{}"}
    trash_page(app)

    response = api_client.post(url, body, format="json", **headers)

    assert response.status_code == 404
    assert response.json()["error"] == "ERROR_DATA_SOURCE_DOES_NOT_EXIST"


@pytest.mark.django_db
def test_table_linked_to_a_trashed_data_source_is_duplicated_and_published_without_it(
    data_fixture, app
):
    trash_data_source(app)

    published = publish(data_fixture, app)
    duplicated_page = PageService().duplicate_page(app.user, app.page)

    for page in [published.page_set.get(name="Home"), duplicated_page]:
        table = TableElement.objects.get(page=page)
        assert table.data_source_id is None
        assert table.parent_element.page_id == page.id
        assert table.place_in_container == "1"


@pytest.mark.django_db
def test_trashed_things_are_not_exported_or_duplicated(data_fixture, app):
    data_fixture.create_notification_workflow_action(
        page=app.page, element=app.element, event="click"
    )
    trash_element(app)
    PageService().delete_page(app.user, app.other_page)

    exported = application_type_registry.get("builder").export_serialized(
        app.builder, ImportExportConfig(include_permission_data=False)
    )

    pages = [page for page in exported["pages"] if not page.get("shared")]
    assert [page["name"] for page in pages] == ["Home"]
    assert [element["id"] for element in pages[0]["elements"]] == [app.container.id]
    assert pages[0]["workflow_actions"] == []

    duplicated = CoreHandler().duplicate_application(app.user, app.builder)
    assert list(
        duplicated.page_set.exclude(shared=True).values_list("name", flat=True)
    ) == ["Home"]


@pytest.mark.django_db
def test_children_of_trashed_things_are_hidden_everywhere(data_fixture, app):
    action = data_fixture.create_notification_workflow_action(
        page=app.page, element=app.element, event="click"
    )

    trash_element(app)
    assert not BuilderWorkflowAction.objects.filter(id=action.id).exists()
    TrashHandler.restore_item(app.user, "builder_element", app.element.id)
    assert BuilderWorkflowAction.objects.filter(id=action.id).exists()

    trash_page(app)
    assert not BuilderWorkflowAction.objects.filter(id=action.id).exists()
    assert not Element.objects.filter(page_id=app.page.id).exists()
    assert not DataSource.objects.filter(page_id=app.page.id).exists()
    assert not Page.objects.filter(id=app.page.id).exists()


@pytest.mark.django_db
def test_editor_does_not_get_trashed_things(api_client, app):
    headers = {"HTTP_AUTHORIZATION": f"JWT {app.token}"}
    trash_element(app)

    elements = api_client.get(
        reverse("api:builder:element:list", kwargs={"page_id": app.page.id}), **headers
    ).json()
    assert [element["id"] for element in elements] == [app.container.id]

    trash_page(app)
    response = api_client.get(
        reverse("api:builder:element:list", kwargs={"page_id": app.page.id}), **headers
    )
    assert response.status_code == 404

    application = api_client.get(
        reverse("api:applications:item", kwargs={"application_id": app.builder.id}),
        **headers,
    ).json()
    assert app.page.id not in [page["id"] for page in application["pages"]]
