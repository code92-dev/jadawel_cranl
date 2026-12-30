import uuid
from unittest.mock import patch

import pytest

from jadawel.contrib.builder.elements.actions import (
    CreateElementActionType,
    DeleteElementActionType,
    DuplicateElementActionType,
    MoveElementActionType,
    UpdateElementActionType,
)
from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import (
    CollectionField,
    Element,
    HeaderElement,
    HeadingElement,
    MenuElement,
    MenuItemElement,
)
from jadawel.contrib.builder.elements.registries import element_type_registry
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.pages.service import PageService
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.core.action.models import Action
from jadawel.core.trash.exceptions import CannotRestoreChildBeforeParent
from jadawel.core.trash.handler import TrashHandler

from .helpers import SESSION, redo, remove_from_workspace, undo, undo_fails


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def page(data_fixture, user):
    return data_fixture.create_builder_page(user=user)


def reload(element):
    return ElementHandler().get_element(element.id)


def get_tree(page):
    """
    The place of every live element of the page, in order.
    """

    return [
        (element.id, element.parent_element_id, element.place_in_container)
        for element in Element.objects.filter(page=page)
    ]


@pytest.mark.django_db
def test_undo_redo_create_element(user, page):
    element = CreateElementActionType.do(
        user, element_type_registry.get("heading"), page, value="'Hello'"
    )

    undo(user, page)
    assert get_tree(page) == []

    redo(user, page)
    assert get_tree(page) == [(element.id, None, None)]
    assert reload(element).value["formula"] == "'Hello'"


@pytest.mark.django_db
def test_undo_delete_restores_nesting_and_order(data_fixture, user, page):
    before = data_fixture.create_builder_heading_element(page=page)
    outer = data_fixture.create_builder_column_element(page=page, column_amount=2)
    after = data_fixture.create_builder_heading_element(page=page)
    inner = data_fixture.create_builder_form_container_element(
        page=page, parent_element=outer, place_in_container="1"
    )
    leaves = [
        data_fixture.create_builder_heading_element(
            page=page, parent_element=inner, order=order
        )
        for order in [1, 2, 3]
    ]
    action = data_fixture.create_notification_workflow_action(
        page=page, element=inner, event="submit"
    )
    tree = get_tree(page)

    DeleteElementActionType.do(user, outer)
    assert [id for id, *_ in get_tree(page)] == [before.id, after.id]
    # Renumbering the page keeps the place of what is in the trash.
    ElementService().recalculate_full_orders(user, page)

    undo(user, page)
    assert get_tree(page) == tree
    assert BuilderWorkflowAction.objects.filter(id=action.id).exists()

    redo(user, page)
    assert [id for id, *_ in get_tree(page)] == [before.id, after.id]
    assert Element.trash.filter(page=page).count() == 2 + len(leaves)


@pytest.mark.django_db
def test_restoring_a_container_leaves_earlier_deleted_children_in_the_trash(
    data_fixture, user, page
):
    container = data_fixture.create_builder_column_element(page=page)
    child = data_fixture.create_builder_heading_element(
        page=page, parent_element=container, place_in_container="0"
    )
    ElementService().delete_element(user, child)
    ElementService().delete_element(user, container)

    with pytest.raises(CannotRestoreChildBeforeParent):
        TrashHandler.restore_item(user, "builder_element", child.id)

    TrashHandler.restore_item(user, "builder_element", container.id)
    assert get_tree(page) == [(container.id, None, None)]

    TrashHandler.restore_item(user, "builder_element", child.id)
    assert get_tree(page) == [
        (container.id, None, None),
        (child.id, container.id, "0"),
    ]


@pytest.mark.django_db
def test_restore_in_a_column_that_is_gone(data_fixture, user, page):
    container = data_fixture.create_builder_column_element(page=page, column_amount=3)
    child = data_fixture.create_builder_heading_element(
        page=page, parent_element=container, place_in_container="2"
    )
    ElementService().delete_element(user, child)
    ElementService().update_element(user, container, column_amount=1)

    TrashHandler.restore_item(user, "builder_element", child.id)

    assert reload(child).place_in_container == "0"


@pytest.mark.django_db
def test_undo_redo_update_only_changes_what_was_updated(data_fixture, user, page):
    background = data_fixture.create_user_file()
    element = data_fixture.create_builder_heading_element(page=page, value="'Old'")

    UpdateElementActionType.do(
        user,
        element,
        value="'New'",
        styles={"typography": {"heading_1_font_size": 40}},
        style_background="image",
        style_background_file=background,
        css_classes="mine",
        visibility="not-logged",
    )
    # Somebody else changes something else in the meantime.
    ElementService().update_element(user, reload(element), style_padding_top=33)

    undo(user, page)
    element = reload(element)
    assert element.value["formula"] == "'Old'"
    assert element.styles == {}
    assert element.style_background_file_id is None
    assert element.css_classes == ""
    assert element.visibility == "all"
    assert element.style_padding_top == 33

    redo(user, page)
    element = reload(element)
    assert element.value["formula"] == "'New'"
    assert element.styles == {"typography": {"heading_1_font_size": 40}}
    assert element.style_background_file_id == background.id
    assert element.css_classes == "mine"
    assert element.visibility == "not-logged"
    assert element.style_padding_top == 33


@pytest.mark.django_db
def test_update_that_changes_nothing_is_not_an_action(data_fixture, user, page):
    element = data_fixture.create_builder_heading_element(page=page, level=2)

    UpdateElementActionType.do(user, element, level=2)

    assert not Action.objects.exists()


@pytest.mark.django_db
def test_undo_redo_table_columns_and_their_click_actions(data_fixture, user, page):
    kept_uid, removed_uid = uuid.uuid4(), uuid.uuid4()
    table = data_fixture.create_builder_table_element(
        page=page,
        fields=[
            {
                "uid": kept_uid,
                "name": "Name",
                "type": "text",
                "config": {"value": "'x'"},
                "styles": {"cell": {"width": 3}},
            },
            {
                "uid": removed_uid,
                "name": "Click",
                "type": "button",
                "config": {"label": "'Go'"},
            },
        ],
    )
    action = data_fixture.create_notification_workflow_action(
        page=page, element=table, event=f"{removed_uid}_click"
    )
    # A copy of the page has columns of its own, which must stay out of this.
    other_table = data_fixture.create_builder_table_element(page=page, fields=[])
    other_action = data_fixture.create_notification_workflow_action(
        page=page, element=other_table, event=f"{removed_uid}_click"
    )

    def get_columns():
        return [
            (field.uid, field.name, field.type, field.styles)
            for field in CollectionField.objects.filter(tableelement=table)
        ]

    columns = get_columns()

    UpdateElementActionType.do(
        user,
        table,
        fields=[
            {
                "uid": kept_uid,
                "name": "Renamed",
                "type": "text",
                "config": {"value": "'x'"},
            }
        ],
    )
    assert [name for _, name, *_ in get_columns()] == ["Renamed"]
    assert list(BuilderWorkflowAction.objects.all().values_list("id", flat=True)) == [
        other_action.id
    ]

    undo(user, page)
    assert get_columns() == columns
    assert BuilderWorkflowAction.objects.filter(id=action.id).exists()

    redo(user, page)
    assert [name for _, name, *_ in get_columns()] == ["Renamed"]
    assert not BuilderWorkflowAction.objects.filter(id=action.id).exists()

    undo(user, page)
    assert BuilderWorkflowAction.objects.filter(id=action.id).exists()


@pytest.mark.django_db
def test_click_actions_of_a_removed_column_are_not_in_the_trash_of_the_user(
    data_fixture, user, page
):
    uid = uuid.uuid4()
    table = data_fixture.create_builder_table_element(
        page=page,
        fields=[{"uid": uid, "name": "B", "type": "button", "config": {"label": "''"}}],
    )
    data_fixture.create_notification_workflow_action(
        page=page, element=table, event=f"{uid}_click"
    )
    UpdateElementActionType.do(user, table, fields=[])

    contents = TrashHandler.get_trash_contents(
        user, page.builder.workspace_id, page.builder_id
    )

    assert list(contents) == []


@pytest.mark.django_db
def test_undo_redo_menu_items(data_fixture, user, page):
    target = data_fixture.create_builder_page(builder=page.builder)
    menu = MenuElement.objects.create(page=page, order=1)
    parent_uid, child_uid, button_uid = [str(uuid.uuid4()) for _ in range(3)]
    link = {
        "type": "link",
        "variant": "link",
        "navigation_type": "page",
        "navigate_to_page_id": target.id,
        "page_parameters": [],
        "query_parameters": [],
        "target": "self",
    }
    ElementService().update_element(
        user,
        menu,
        menu_items=[
            {
                **link,
                "uid": parent_uid,
                "name": "Parent",
                "children": [
                    {**link, "type": "button", "uid": child_uid, "name": "Child"}
                ],
            },
            {"type": "button", "uid": button_uid, "name": "Button"},
        ],
    )
    child_action, button_action = [
        data_fixture.create_notification_workflow_action(
            page=page, element=menu, event=f"{uid}_click"
        )
        for uid in [child_uid, button_uid]
    ]

    def get_items():
        return [
            (
                str(item.uid),
                item.name,
                item.navigate_to_page_id,
                str(item.parent_menu_item.uid) if item.parent_menu_item else None,
            )
            for item in MenuItemElement.objects.filter(menuelement=menu).order_by(
                "parent_menu_item_id", "menu_item_order"
            )
        ]

    items = sorted(get_items())
    assert len(items) == 3

    UpdateElementActionType.do(
        user,
        ElementHandler().get_element(menu.id),
        menu_items=[
            {
                **link,
                "uid": parent_uid,
                "name": "Parent",
                "children": [
                    {**link, "type": "button", "uid": child_uid, "name": "Child"}
                ],
            }
        ],
    )
    assert len(get_items()) == 2
    # The action of the nested item is still there, its item was not removed.
    assert BuilderWorkflowAction.objects.filter(id=child_action.id).exists()
    assert not BuilderWorkflowAction.objects.filter(id=button_action.id).exists()

    undo(user, page)
    assert sorted(get_items()) == items
    assert BuilderWorkflowAction.objects.filter(id=button_action.id).exists()

    redo(user, page)
    assert len(get_items()) == 2


@pytest.mark.django_db
def test_undo_redo_choice_options_and_property_options(data_fixture, user, page):
    choice = data_fixture.create_builder_choice_element(page=page)
    options = [{"value": "1", "name": "One"}, {"value": None, "name": "Two"}]
    ElementService().update_element(user, choice, options=options)

    def get_options():
        return list(
            choice.choiceelementoption_set.order_by("id").values("value", "name")
        )

    UpdateElementActionType.do(user, choice, options=[{"value": "3", "name": "Three"}])
    undo(user, page)
    assert get_options() == options
    redo(user, page)
    assert get_options() == [{"value": "3", "name": "Three"}]

    table = data_fixture.create_builder_table_element(page=page)
    data_source_id = table.data_source_id
    ElementService().update_element(
        user,
        table,
        property_options=[
            {
                "schema_property": "field_1",
                "filterable": True,
                "sortable": False,
                "searchable": True,
            }
        ],
    )
    # Changing the data source drops the options.
    UpdateElementActionType.do(user, reload(table), data_source_id=None)
    assert reload(table).property_options.count() == 0

    undo(user, page)
    table = reload(table)
    assert table.data_source_id == data_source_id
    assert table.property_options.get().schema_property == "field_1"
    assert table.property_options.get().filterable is True


@pytest.mark.django_db
def test_undo_removed_column_moves_the_children_back(data_fixture, user, page):
    container = data_fixture.create_builder_column_element(page=page, column_amount=3)
    children = [
        data_fixture.create_builder_heading_element(
            page=page, parent_element=container, place_in_container=place, order=order
        )
        for place, order in [("0", 1), ("1", 1), ("2", 1), ("2", 2)]
    ]
    places = {
        child.id: (reload(child).place_in_container, reload(child).order)
        for child in children
    }

    UpdateElementActionType.do(user, container, column_amount=1)
    assert {reload(child).place_in_container for child in children} == {"0"}

    undo(user, page)
    assert {
        child.id: (reload(child).place_in_container, reload(child).order)
        for child in children
    } == places

    redo(user, page)
    assert {reload(child).place_in_container for child in children} == {"0"}


@pytest.mark.django_db
def test_undo_redo_move(data_fixture, user, page):
    container = data_fixture.create_builder_column_element(page=page)
    a, b, c = [data_fixture.create_builder_heading_element(page=page) for _ in range(3)]
    tree = get_tree(page)

    MoveElementActionType.do(user, page, a, container, "0")
    moved = get_tree(page)
    assert moved != tree
    # The nearest follower is gone, so the next one is used.
    ElementService().delete_element(user, b)

    undo(user, page)
    assert get_tree(page) == [item for item in tree if item[0] != b.id]

    TrashHandler.restore_item(user, "builder_element", b.id)
    redo(user, page)
    assert (a.id, container.id, "0") in get_tree(page)
    assert c.id in [id for id, *_ in get_tree(page)]


@pytest.mark.django_db
def test_undo_move_to_the_shared_page_links_the_data_source_again(
    data_fixture, user, page
):
    shared_page = page.builder.shared_page
    header = data_fixture.create_builder_element(HeaderElement, user, shared_page)
    table = data_fixture.create_builder_table_element(page=page)
    table.property_options.create(schema_property="field_1", sortable=True)
    data_source_id = table.data_source_id

    MoveElementActionType.do(user, shared_page, table, header, None)
    assert reload(table).data_source_id is None
    assert reload(table).page_id == shared_page.id

    undo(user, page)
    table = reload(table)
    assert table.page_id == page.id
    assert table.parent_element_id is None
    assert table.data_source_id == data_source_id
    assert table.property_options.get().schema_property == "field_1"


@pytest.mark.django_db
def test_shared_elements_are_undone_from_any_page(data_fixture, user, page):
    other_page = data_fixture.create_builder_page(builder=page.builder)
    header = CreateElementActionType.do(
        user,
        element_type_registry.get("header"),
        page.builder.shared_page,
        share_type="only",
        pages=[page, other_page],
    )
    # Deleting a page the header is on, and restoring it, must keep the header there.
    PageService().delete_page(user, other_page)
    UpdateElementActionType.do(user, reload(header), share_type="except", pages=[])
    undo(user, page)
    TrashHandler.restore_item(user, "builder_page", other_page.id)
    header = reload(header)
    assert header.share_type == "only"
    assert set(header.pages.values_list("id", flat=True)) == {page.id, other_page.id}

    undo(user, other_page)
    assert not Element.objects.filter(id=header.id).exists()


@pytest.mark.django_db
def test_undo_redo_duplicate(data_fixture, user, page):
    container = data_fixture.create_builder_column_element(page=page)
    data_fixture.create_builder_heading_element(
        page=page, parent_element=container, place_in_container="0"
    )
    DuplicateElementActionType.do(user, container)
    tree = get_tree(page)
    assert len(tree) == 4

    undo(user, page)
    assert len(get_tree(page)) == 2

    redo(user, page)
    assert get_tree(page) == tree


@pytest.mark.django_db
def test_undo_checks_permissions_and_the_session(data_fixture, user, page):
    element = data_fixture.create_builder_heading_element(page=page)
    other_user = data_fixture.create_user(
        workspace=page.builder.workspace, session_id="other"
    )
    other_element = data_fixture.create_builder_heading_element(page=page)
    DeleteElementActionType.do(user, element)
    DeleteElementActionType.do(other_user, other_element)

    undo(user, page)
    assert [id for id, *_ in get_tree(page)] == [element.id]

    DeleteElementActionType.do(user, element)
    remove_from_workspace(user, page.builder.workspace)
    undo_fails(user, page)
    assert get_tree(page) == []


@pytest.mark.django_db
def test_permanently_deleting_an_element_cleans_up_its_columns(
    data_fixture, user, page
):
    container = data_fixture.create_builder_column_element(page=page)
    data_fixture.create_builder_table_element(
        page=page, parent_element=container, place_in_container="0"
    )
    assert CollectionField.objects.count() == 3
    ElementService().delete_element(user, container)
    assert CollectionField.objects.count() == 3

    TrashHandler.empty(user, page.builder.workspace_id, page.builder_id)
    TrashHandler.permanently_delete_marked_trash()

    assert CollectionField.objects.count() == 0
    assert not Element.objects_and_trash.filter(page=page).exists()


@pytest.mark.django_db(transaction=True)
@patch("jadawel.contrib.builder.ws.element.signals.broadcast_to_permitted_users")
def test_trash_and_restore_are_broadcast_with_everything_inside(
    mock_broadcast, data_fixture, user, page
):
    container = data_fixture.create_builder_column_element(page=page)
    child = data_fixture.create_builder_heading_element(
        page=page, parent_element=container, place_in_container="0"
    )
    action = data_fixture.create_notification_workflow_action(
        page=page, element=child, event="click"
    )

    DeleteElementActionType.do(user, container)
    payload = mock_broadcast.delay.call_args[0][4]
    assert payload == {
        "type": "element_deleted",
        "element_id": container.id,
        "element_ids": [child.id, container.id],
        "page_id": page.id,
    }

    undo(user, page)
    payload, web_socket_id = mock_broadcast.delay.call_args[0][4:6]
    assert payload["type"] == "elements_created"
    assert payload["page_id"] == page.id
    assert [element["id"] for element in payload["elements"]] == [
        container.id,
        child.id,
    ]
    assert [item["id"] for item in payload["workflow_actions"]] == [action.id]
    assert web_socket_id is None


@pytest.mark.django_db
def test_old_elements_are_not_trashed(data_fixture, page):
    element = HeadingElement.objects.create(page=page, order=1)

    assert Element.objects.get(id=element.id).trashed is False
