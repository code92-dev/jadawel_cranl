from unittest.mock import patch

from django.urls import reverse

import pytest

from jadawel.contrib.builder.elements.models import CollectionField, LinkElement
from jadawel.contrib.builder.pages.actions import (
    CreatePageActionType,
    DeletePageActionType,
    DuplicatePageActionType,
    OrderPagesActionType,
    UpdatePageActionType,
)
from jadawel.contrib.builder.pages.exceptions import SharedPageIsReadOnly
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.pages.service import PageService
from jadawel.core.exceptions import UserNotInWorkspace
from jadawel.core.trash.handler import TrashHandler

from .helpers import SESSION, redo, remove_from_workspace, undo, undo_fails


@pytest.fixture
def user(data_fixture):
    return data_fixture.create_user(session_id=SESSION)


@pytest.fixture
def builder(data_fixture, user):
    return data_fixture.create_builder_application(user=user)


def get_names(builder):
    return list(
        Page.objects_without_shared.filter(builder=builder).values_list(
            "name", flat=True
        )
    )


@pytest.mark.django_db
def test_undo_redo_create_page(user, builder):
    page = CreatePageActionType.do(user, builder, "Home", "/home")

    undo(user, page)
    assert get_names(builder) == []

    redo(user, page)
    assert get_names(builder) == ["Home"]


@pytest.mark.django_db
def test_undo_redo_update_page(data_fixture, user, builder):
    page = data_fixture.create_builder_page(
        builder=builder, name="Home", path="/home", path_params=[]
    )
    UpdatePageActionType.do(
        user,
        page,
        name="Start",
        path="/start/:id",
        path_params=[{"name": "id", "type": "numeric"}],
        visibility="logged-in",
    )

    undo(user, page)
    page.refresh_from_db()
    assert (page.name, page.path, page.path_params) == ("Home", "/home", [])
    assert page.visibility == "all"

    redo(user, page)
    page.refresh_from_db()
    assert (page.name, page.path) == ("Start", "/start/:id")
    assert page.path_params == [{"name": "id", "type": "numeric"}]
    assert page.visibility == "logged-in"


@pytest.mark.django_db
def test_undo_redo_delete_page_keeps_its_place(data_fixture, user, builder):
    pages = [
        data_fixture.create_builder_page(builder=builder, name=name, path=f"/{name}")
        for name in ["a", "b", "c"]
    ]

    DeletePageActionType.do(user, pages[1])
    assert get_names(builder) == ["a", "c"]
    PageService().order_pages(user, builder, [pages[2].id, pages[0].id])
    PageService().order_pages(user, builder, [pages[0].id, pages[2].id])

    undo(user, pages[0])
    assert get_names(builder) == ["a", "b", "c"]

    redo(user, pages[0])
    assert get_names(builder) == ["a", "c"]


@pytest.mark.django_db
def test_undo_redo_duplicate_page(data_fixture, user, builder):
    page = data_fixture.create_builder_page(builder=builder, name="Home", path="/home")
    data_fixture.create_builder_heading_element(page=page)
    clone = DuplicatePageActionType.do(user, page)

    undo(user, page)
    assert get_names(builder) == ["Home"]

    redo(user, page)
    assert get_names(builder) == ["Home", "Home 2"]
    assert clone.element_set.count() == 1


@pytest.mark.django_db
def test_undo_redo_order_pages(data_fixture, user, builder):
    a, b, c = [
        data_fixture.create_builder_page(builder=builder, name=name, path=f"/{name}")
        for name in ["a", "b", "c"]
    ]
    OrderPagesActionType.do(user, builder, [c.id, a.id, b.id])
    assert get_names(builder) == ["c", "a", "b"]

    undo(user, a)
    assert get_names(builder) == ["a", "b", "c"]

    redo(user, a)
    assert get_names(builder) == ["c", "a", "b"]


@pytest.mark.django_db
def test_name_and_path_of_a_trashed_page_can_be_used_again(data_fixture, user, builder):
    page = data_fixture.create_builder_page(
        builder=builder, name="Product", path="/product/:id", path_params=[]
    )
    DeletePageActionType.do(user, page)

    # The same path with another parameter name counts as the same path.
    new_page = PageService().create_page(
        user,
        builder,
        "Product",
        "/product/:slug",
        path_params=[{"name": "slug", "type": "text"}],
    )
    assert new_page.id

    undo(user, new_page)

    page.refresh_from_db()
    assert page.trashed is False
    assert (page.name, page.path) == ("Product 2", "/product/:id/2")
    new_page.refresh_from_db()
    assert (new_page.name, new_page.path) == ("Product", "/product/:slug")


@pytest.mark.django_db
def test_duplicating_a_page_whose_copy_is_in_the_trash(data_fixture, user, builder):
    page = data_fixture.create_builder_page(builder=builder, name="Home", path="/home")
    clone = PageService().duplicate_page(user, page)
    PageService().delete_page(user, clone)

    second_clone = PageService().duplicate_page(user, page)

    assert (second_clone.name, second_clone.path) == (clone.name, clone.path)


@pytest.mark.django_db
def test_shared_page_cannot_be_trashed(user, builder):
    with pytest.raises(SharedPageIsReadOnly):
        PageService().delete_page(user, builder.shared_page)


@pytest.mark.django_db
def test_links_to_a_page_survive_the_trash_but_not_the_permanent_deletion(
    data_fixture, user, builder
):
    page = data_fixture.create_builder_page(builder=builder)
    target = data_fixture.create_builder_page(builder=builder)
    link = data_fixture.create_builder_link_element(page=page, navigate_to_page=target)
    data_fixture.create_builder_table_element(
        page=page,
        fields=[
            {
                "name": "Link",
                "type": "link",
                "config": {
                    "navigation_type": "page",
                    "navigate_to_page_id": target.id,
                    "page_parameters": [],
                },
            }
        ],
    )

    def get_links():
        return (
            LinkElement.objects.get(id=link.id).navigate_to_page_id,
            CollectionField.objects.get().config["navigate_to_page_id"],
        )

    DeletePageActionType.do(user, target)
    undo(user, page)
    assert get_links() == (target.id, target.id)

    DeletePageActionType.do(user, target)
    target.refresh_from_db()
    TrashHandler.permanently_delete(target)
    assert get_links() == (None, None)


@pytest.mark.django_db
def test_undo_only_touches_the_changes_of_the_own_session(data_fixture, user, builder):
    other_user = data_fixture.create_user(
        workspace=builder.workspace, session_id="another-session"
    )
    page = CreatePageActionType.do(user, builder, "Mine", "/mine")
    CreatePageActionType.do(other_user, builder, "Theirs", "/theirs")

    undo(user, page)
    assert get_names(builder) == ["Theirs"]

    undo(other_user, page, session="another-session")
    assert get_names(builder) == []


@pytest.mark.django_db
def test_undo_checks_the_permissions_again(data_fixture, user, builder):
    page = data_fixture.create_builder_page(builder=builder, name="Home", path="/home")
    DeletePageActionType.do(user, page)
    remove_from_workspace(user, builder.workspace)

    undo_fails(user, page)

    assert Page.trash.filter(id=page.id).exists()


@pytest.mark.django_db
def test_restore_page_of_another_workspace_is_refused(data_fixture, user, builder):
    page = data_fixture.create_builder_page(builder=builder)
    PageService().delete_page(user, page)

    with pytest.raises(UserNotInWorkspace):
        TrashHandler.restore_item(data_fixture.create_user(), "builder_page", page.id)


@pytest.mark.django_db(transaction=True)
@patch("jadawel.contrib.builder.ws.page.signals.broadcast_to_permitted_users")
def test_undoing_a_deletion_is_broadcast_to_everyone(
    mock_broadcast, data_fixture, user, builder
):
    page = data_fixture.create_builder_page(builder=builder)
    DeletePageActionType.do(user, page)
    mock_broadcast.reset_mock()

    undo(user, page)

    args = mock_broadcast.delay.call_args[0]
    assert args[4]["type"] == "page_created"
    assert args[4]["page"]["id"] == page.id
    # Without a web socket id to leave out, the editor that undid it hears it too.
    assert args[5] is None


@pytest.mark.django_db
def test_page_can_be_deleted_undone_and_redone_through_the_api(
    api_client, data_fixture
):
    user, token = data_fixture.create_user_and_token()
    builder = data_fixture.create_builder_application(user=user)
    page = data_fixture.create_builder_page(builder=builder)
    headers = {
        "HTTP_AUTHORIZATION": f"JWT {token}",
        "HTTP_CLIENTSESSIONID": SESSION,
    }
    scopes = {
        "scopes": {
            "application": builder.id,
            "page": page.id,
            "shared_page": builder.shared_page.id,
        }
    }

    response = api_client.delete(
        reverse("api:builder:pages:item", kwargs={"page_id": page.id}), **headers
    )
    assert response.status_code == 204
    assert not Page.objects.filter(id=page.id).exists()

    contents = api_client.get(
        reverse("api:trash:contents", kwargs={"workspace_id": builder.workspace_id}),
        {"application_id": builder.id},
        **headers,
    ).json()
    assert [
        (entry["trash_item_type"], entry["name"]) for entry in contents["results"]
    ] == [("builder_page", page.name)]

    response = api_client.patch(
        reverse("api:user:undo"), scopes, format="json", **headers
    )
    assert response.status_code == 200
    assert response.json()["result_code"] == "SUCCESS"
    assert Page.objects.filter(id=page.id).exists()

    response = api_client.patch(
        reverse("api:user:redo"), scopes, format="json", **headers
    )
    assert response.json()["result_code"] == "SUCCESS"
    assert not Page.objects.filter(id=page.id).exists()
