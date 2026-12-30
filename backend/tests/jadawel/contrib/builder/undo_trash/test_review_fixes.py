"""
Undoing and restoring while somebody else works on the same application.
"""

import uuid

from django.urls import reverse

import pytest

from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.domains.handler import DomainHandler
from jadawel.contrib.builder.elements.actions import UpdateElementActionType
from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import (
    ChoiceElementOption,
    CollectionField,
    MenuElement,
    MenuItemElement,
)
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.pages.actions import UpdatePageActionType
from jadawel.contrib.builder.pages.service import PageService
from jadawel.contrib.builder.workflow_actions.actions import (
    DeleteBuilderWorkflowActionActionType,
)
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.core.action.models import Action
from jadawel.core.handler import CoreHandler
from jadawel.core.trash.exceptions import TrashItemRestorationDisallowed
from jadawel.core.trash.handler import TrashHandler

from .helpers import SESSION, redo, undo, undo_fails


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def colleague(data_fixture, page):
    return data_fixture.create_user(
        workspace=page.builder.workspace, session_id="another-session"
    )


@pytest.fixture
def page(data_fixture, user):
    return data_fixture.create_builder_page(user=user, name="Home", path="/home")


@pytest.fixture
def call(api_client, data_fixture, user):
    def call(method, name, data=None, by=None, status=(200, 204), **kwargs):
        token = data_fixture.generate_token(by or user)
        response = getattr(api_client, method)(
            reverse(f"api:{name}", kwargs=kwargs),
            data,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
            HTTP_CLIENTSESSIONID="another-session" if by else SESSION,
        )
        assert response.status_code in status, response.content
        return response.json() if response.content else None

    return call


def reload(element):
    return ElementHandler().get_element(element.id)


def button_column(uid, name="Go"):
    return {
        "uid": str(uid),
        "name": name,
        "type": "button",
        "config": {"label": f"'{name}'"},
        "styles": {},
    }


def menu_button(uid, name="Go"):
    return {
        "uid": str(uid),
        "name": name,
        "type": "button",
        "variant": "button",
        "navigation_type": "page",
        "navigate_to_page_id": None,
        "page_parameters": [],
        "query_parameters": [],
        "target": "self",
        "children": [],
    }


def make_table(data_fixture, user, page, uid):
    return data_fixture.create_builder_table_element(
        page=page, fields=[button_column(uid)]
    )


def make_menu(data_fixture, user, page, uid):
    menu = MenuElement.objects.create(page=page, order=1)
    return ElementService().update_element(user, menu, menu_items=[menu_button(uid)])


LISTS = {
    "column": (make_table, "fields", button_column),
    "menu item": (make_menu, "menu_items", menu_button),
}


@pytest.fixture(params=LISTS)
def clickable(request, data_fixture, user, page):
    """
    An element with something to click on, whose action was deleted by the user before a
    colleague removed what is clicked on.
    """

    make, key, item = LISTS[request.param]

    class Clickable:
        uid = uuid.uuid4()
        element = make(data_fixture, user, page, uid)
        name = key
        make_item = staticmethod(item)

    clickable = Clickable()
    clickable.action = data_fixture.create_notification_workflow_action(
        page=page, element=clickable.element, event=f"{clickable.uid}_click"
    )
    return clickable


@pytest.mark.django_db
def test_action_is_not_restored_without_what_starts_it(
    user, colleague, page, clickable, call
):
    action = clickable.action
    DeleteBuilderWorkflowActionActionType.do(user, action)
    ElementService().update_element(
        colleague, reload(clickable.element), **{clickable.name: []}
    )

    undo_fails(user, page)
    with pytest.raises(TrashItemRestorationDisallowed):
        TrashHandler.restore_item(user, "builder_workflow_action", action.id)
    response = call(
        "patch",
        "trash:restore",
        {"trash_item_type": "builder_workflow_action", "trash_item_id": action.id},
        status=[400],
    )

    assert response["error"] == "ERROR_TRASH_ITEM_DISALLOWED"
    assert "removed" in response["detail"]
    assert not BuilderWorkflowAction.objects.filter(id=action.id).exists()


@pytest.mark.django_db
def test_action_is_restored_with_what_starts_it(user, page, clickable):
    DeleteBuilderWorkflowActionActionType.do(user, clickable.action)

    undo(user, page)

    assert BuilderWorkflowAction.objects.filter(id=clickable.action.id).exists()


@pytest.mark.django_db
def test_app_with_an_action_nothing_starts_can_be_published_and_duplicated(
    data_fixture, user, page, clickable
):
    # The state an application could get into before.
    data_fixture.create_notification_workflow_action(
        page=page, element=clickable.element, event=f"{uuid.uuid4()}_click"
    )

    domain = data_fixture.create_builder_custom_domain(builder=page.builder)
    DomainHandler().publish(domain)
    domain.refresh_from_db()
    app_copy = CoreHandler().duplicate_application(user, page.builder)
    page_copy = PageService().duplicate_page(user, page)
    element_copy = ElementHandler().duplicate_element(reload(clickable.element))

    def get_actions(**filters):
        return BuilderWorkflowAction.objects.filter(**filters).count()

    assert get_actions(page__builder=domain.published_to) == 1
    assert get_actions(page__builder_id=app_copy.id) == 1
    assert get_actions(page=page_copy) == 1
    assert len(element_copy["workflow_actions"]) == 1


@pytest.mark.django_db
def test_undo_sharing_a_data_source_with_the_same_order(user, page, call):
    """
    Both pages count from one, so the first data source keeps its order number.
    """

    def create(name):
        return call(
            "post", "builder:data_source:list", {"name": name}, page_id=page.id
        )["id"]

    def names(of_page):
        return list(
            DataSource.objects.filter(page=of_page).values_list("name", flat=True)
        )

    a = create("A")
    create("B")
    shared_page = page.builder.shared_page
    call(
        "patch",
        "builder:data_source:item",
        {"page_id": shared_page.id},
        data_source_id=a,
    )
    assert names(shared_page) == ["A"]

    undo(user, page)
    assert names(page) == ["A", "B"]

    redo(user, page)
    assert (names(page), names(shared_page)) == (["B"], ["A"])


@pytest.mark.django_db
def test_undo_sharing_a_data_source_whose_order_is_taken(user, colleague, page, call):
    a = call("post", "builder:data_source:list", {"name": "A"}, page_id=page.id)["id"]
    shared_page = page.builder.shared_page
    call(
        "patch",
        "builder:data_source:item",
        {"page_id": shared_page.id},
        data_source_id=a,
    )
    call(
        "post",
        "builder:data_source:list",
        {"name": "B"},
        by=colleague,
        page_id=page.id,
    )

    undo(user, page)

    data_sources = DataSource.objects.filter(page=page)
    assert [d.name for d in data_sources] == ["A", "B"]
    assert len({d.order for d in data_sources}) == 2


@pytest.mark.django_db
def test_undo_page_settings_leaves_the_rename_of_a_colleague(
    user, colleague, page, call
):
    # The form sends everything, whatever was changed.
    settings = {"name": "Home", "path": "/home", "path_params": [], "query_params": []}
    call("patch", "builder:pages:item", {**settings, "path": "/start"}, page_id=page.id)
    call(
        "patch",
        "builder:pages:item",
        {**settings, "path": "/start", "name": "Welcome"},
        by=colleague,
        page_id=page.id,
    )

    undo(user, page)
    page.refresh_from_db()
    assert (page.name, page.path) == ("Welcome", "/home")

    redo(user, page)
    page.refresh_from_db()
    assert (page.name, page.path) == ("Welcome", "/start")


@pytest.mark.django_db
def test_saving_page_settings_without_changes_is_not_an_action(user, page, call):
    settings = {"name": "Home", "path": "/home", "path_params": [], "query_params": []}

    call("patch", "builder:pages:item", settings, page_id=page.id)

    assert not Action.objects.filter(type=UpdatePageActionType.type).exists()


@pytest.mark.django_db
def test_undo_does_not_remove_what_a_colleague_added_to_a_list(
    data_fixture, user, colleague, page, clickable
):
    make_item, key = clickable.make_item, clickable.name
    UpdateElementActionType.do(
        user, clickable.element, **{key: [make_item(clickable.uid, "Mine")]}
    )
    added_uid = uuid.uuid4()
    ElementService().update_element(
        colleague,
        reload(clickable.element),
        **{key: [make_item(clickable.uid, "Mine"), make_item(added_uid, "Theirs")]},
    )
    action = data_fixture.create_notification_workflow_action(
        page=page, element=clickable.element, event=f"{added_uid}_click"
    )

    undo_fails(user, page)

    model = CollectionField if key == "fields" else MenuItemElement
    assert list(model.objects.values_list("name", flat=True)) == ["Mine", "Theirs"]
    assert BuilderWorkflowAction.objects.filter(id=action.id).exists()


@pytest.mark.django_db
def test_undo_does_not_remove_the_choice_option_of_a_colleague(
    data_fixture, user, colleague, page
):
    choice = data_fixture.create_builder_choice_element(page=page)
    mine, theirs = [{"value": name, "name": name} for name in ("mine", "theirs")]
    UpdateElementActionType.do(user, choice, options=[mine])
    ElementService().update_element(colleague, reload(choice), options=[mine, theirs])

    undo_fails(user, page)

    names = ChoiceElementOption.objects.values_list("name", flat=True)
    assert sorted(names) == ["mine", "theirs"]


@pytest.mark.django_db
def test_undo_of_another_setting_works_next_to_a_changed_list(
    data_fixture, user, colleague, page, clickable
):
    UpdateElementActionType.do(user, clickable.element, css_classes="mine")
    ElementService().update_element(
        colleague, reload(clickable.element), **{clickable.name: []}
    )

    undo(user, page)

    assert reload(clickable.element).css_classes == ""


@pytest.fixture
def table(data_fixture, user, page):
    database = data_fixture.create_database_application(
        user=user, workspace=page.builder.workspace
    )
    table = data_fixture.create_database_table(user=user, database=database)
    table.text_fields = [
        data_fixture.create_text_field(table=table, name=name) for name in "ab"
    ]
    return table


@pytest.mark.django_db
def test_undo_does_not_remove_the_filter_or_sort_of_a_colleague(
    data_fixture, user, colleague, page, call, table
):
    first, second = table.text_fields
    integration = data_fixture.create_local_jadawel_integration(
        application=page.builder, user=user, authorized_user=user
    )
    data_source = data_fixture.create_builder_local_jadawel_list_rows_data_source(
        page=page, integration=integration, table=table
    )

    def make(key, field):
        if key == "sortings":
            return {"field": field.id, "order_by": "ASC"}
        return {
            "field": field.id,
            "type": "equal",
            "value": {"formula": "'x'"},
            "value_is_formula": True,
        }

    def patch(data, by=None):
        call(
            "patch",
            "builder:data_source:item",
            data,
            by=by,
            data_source_id=data_source.id,
        )

    def count():
        service = data_source.service.specific
        return service.service_filters.count(), service.service_sorts.count()

    patch({"filters": [make("filters", first)]})
    patch({"filters": [make("filters", f) for f in (first, second)]}, by=colleague)
    undo_fails(user, page)
    assert count() == (2, 0)

    patch({"sortings": [make("sortings", first)]})
    patch({"sortings": [make("sortings", f) for f in (first, second)]}, by=colleague)
    undo_fails(user, page)
    assert count() == (2, 2)


@pytest.mark.django_db
def test_undo_does_not_remove_the_header_of_a_colleague(
    data_fixture, user, colleague, page, call
):
    button = data_fixture.create_builder_button_element(page=page)
    id = call(
        "post",
        "builder:workflow_action:list",
        {"type": "http_request", "event": "click", "element_id": button.id},
        page_id=page.id,
    )["id"]

    def patch(names, by=None):
        headers = [{"key": name, "value": f"'{name}-token'"} for name in names]
        call(
            "patch",
            "builder:workflow_action:item",
            {"service": {"type": "http_request", "headers": headers}},
            by=by,
            workflow_action_id=id,
        )

    def get_names():
        service = BuilderWorkflowAction.objects.get(id=id).specific.service.specific
        return [header.key for header in service.headers.all()]

    patch(["mine"])
    undo(user, page)
    assert get_names() == []
    redo(user, page)
    assert get_names() == ["mine"]

    patch(["mine", "theirs"], by=colleague)
    undo_fails(user, page)
    assert get_names() == ["mine", "theirs"]


@pytest.mark.django_db
def test_undo_does_not_remove_the_field_mapping_of_a_colleague(
    data_fixture, user, colleague, page, call, table
):
    integration = data_fixture.create_local_jadawel_integration(
        application=page.builder, user=user, authorized_user=user
    )
    button = data_fixture.create_builder_button_element(page=page)
    id = call(
        "post",
        "builder:workflow_action:list",
        {"type": "create_row", "event": "click", "element_id": button.id},
        page_id=page.id,
    )["id"]

    def patch(fields, by=None):
        service = {
            "type": "local_jadawel_upsert_row",
            "table_id": table.id,
            "integration_id": integration.id,
            "field_mappings": [
                {"field_id": f.id, "value": {"formula": "'a'"}, "enabled": True}
                for f in fields
            ],
        }
        call(
            "patch",
            "builder:workflow_action:item",
            {"service": service},
            by=by,
            workflow_action_id=id,
        )

    patch([])
    patch(table.text_fields[:1])
    patch(table.text_fields, by=colleague)

    undo_fails(user, page)

    service = BuilderWorkflowAction.objects.get(id=id).specific.service.specific
    assert service.field_mappings.count() == 2
