"""The edit link of a row reaches no viewer, whoever read the row and whenever.

A link opens its row in a form for anyone who has it, signed in or not. The tables leave
the field out for a viewer (test_viewer_form_links.py). These are the places that read
the table as somebody else, or that kept what was read before.
"""

import json

from django.shortcuts import reverse

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator

from arabase.dashboard.share.handler import DashboardShareHandler
from arabase.permissions.stored_edit_links import EditLinkFilter, without_edit_links
from jadawel.config.asgi import application
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.utils.row_edit import build_row_edit_url
from jadawel.contrib.database.tokens.models import TokenPermission
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.contrib.integrations.local_jadawel.models import LocalJadawelListRows
from jadawel.core.notifications.handler import NotificationHandler
from jadawel.core.user_sources.user_source_user import UserSourceUser
from jadawel.ws.tasks import broadcast_to_users
from tests.arabase.viewer_world import DB, World


@pytest.fixture
def world(data_fixture, api_client):
    world = World(data_fixture, api_client)
    world.link = FieldHandler().create_field(
        world.admin,
        world.table,
        "form_view_edit_row",
        name="Edit link",
        form_view_id=world.form.id,
    )
    world.model = world.table.get_model()
    world.url = build_row_edit_url(
        str(world.value(field=world.link)), world.form, world.link.id
    )
    return world


def shows_the_link(response):
    assert response.status_code < 300, response.content
    text = response.content.decode()
    return "edit_token" in text or "form_view_edit_row" in text


def assert_only_the_viewer_goes_without(world, *request):
    """A viewer gets the same answer as a member does, but for the link."""

    member = world.request(world.member_token, *request)
    viewer = world.request(world.viewer_token, *request)
    assert shows_the_link(member)
    assert not shows_the_link(viewer)
    assert member.json().__class__ is viewer.json().__class__
    return member.json(), viewer.json()


# -- Data sources ----------------------------------------------------------------


@pytest.fixture
def page_source(world):
    return world.fixture.create_builder_local_jadawel_list_rows_data_source(
        page=world.page, integration=world.integration, table=world.table, name="Rows"
    )


@pytest.fixture
def dashboard_source(world):
    return world.fixture.create_dashboard_data_source(
        dashboard=world.dashboard,
        service_model_class=LocalJadawelListRows,
        integration=world.fixture.create_local_jadawel_integration(
            application=world.dashboard, user=world.admin, authorized_user=world.admin
        ),
        table=world.table,
    )


def without_field(world, row):
    return {
        k: v for k, v in row.items() if k not in (world.link.db_column, "Edit link")
    }


@pytest.mark.django_db
def test_the_data_source_of_a_page_gives_a_viewer_no_link(world, page_source):
    source = {"data_source_id": page_source.id}
    for request in [
        ("post", "api:builder:data_source:dispatch", source),
        ("post", "api:builder:data_source:dispatch-all", {"page_id": world.page.id}),
    ]:
        member, viewer = assert_only_the_viewer_goes_without(world, *request)
        member = member.get(str(page_source.id), member)["results"]
        viewer = viewer.get(str(page_source.id), viewer)["results"]
        assert len(viewer) == 2
        assert viewer == [without_field(world, row) for row in member]

    # The interface is told of the fields before it asks for the rows.
    member, viewer = assert_only_the_viewer_goes_without(
        world, "get", "api:builder:data_source:list", {"page_id": world.page.id}
    )
    fields = [
        set(sources[0]["schema"]["items"]["properties"]) for sources in (member, viewer)
    ]
    assert fields[0] - fields[1] == {world.link.db_column}


@pytest.mark.django_db
def test_the_data_source_of_a_dashboard_gives_a_viewer_no_link(world, dashboard_source):
    member, viewer = assert_only_the_viewer_goes_without(
        world,
        "post",
        "api:dashboard:data_sources:dispatch",
        {"data_source_id": dashboard_source.id},
    )
    assert viewer["results"] == [without_field(world, row) for row in member["results"]]

    member, viewer = assert_only_the_viewer_goes_without(
        world,
        "get",
        "api:dashboard:data_sources:list",
        {"dashboard_id": world.dashboard.id},
    )
    fields = [
        set(sources[-1]["schema"]["items"]["properties"])
        for sources in (member, viewer)
    ]
    assert fields[0] - fields[1] == {world.link.db_column}


@pytest.mark.django_db
def test_a_visitor_of_a_published_page_gets_what_the_page_shows(
    world, page_source, api_client
):
    world.fixture.create_builder_heading_element(
        page=world.page,
        value=f"get('data_source.{page_source.id}.*.{world.link.db_column}')",
    )
    world.builder.workspace = None
    world.builder.save()
    world.fixture.create_builder_custom_domain(published_to=world.builder)

    response = api_client.post(
        reverse(
            "api:builder:domains:public_dispatch",
            kwargs={"data_source_id": page_source.id},
        )
    )

    assert response.status_code == 200, response.content
    assert response.json()["results"][0] == {"Edit link": world.url}


@pytest.mark.django_db
def test_a_visitor_of_a_shared_dashboard_gets_what_it_shows(
    world, dashboard_source, api_client
):
    url = reverse(
        "api:arabase:public_dashboard_dispatch",
        kwargs={
            "slug": DashboardShareHandler().create_share(world.dashboard).slug,
            "data_source_id": dashboard_source.id,
        },
    )
    visitor = api_client.post(url)
    member = api_client.post(url, HTTP_AUTHORIZATION=f"JWT {world.member_token}")

    assert visitor.status_code == 200, visitor.content
    assert visitor.content == member.content


# -- What was kept ---------------------------------------------------------------


@pytest.mark.django_db
def test_the_automation_history_gives_a_viewer_no_link(world):
    history = world.fixture.create_automation_workflow_history(workflow=world.workflow)
    node_history = world.fixture.create_automation_node_history(
        workflow_history=history, node=world.node
    )
    world.fixture.create_automation_node_result(
        node_history=node_history,
        result={
            "results": [{"id": world.row.id, "Name": "first", "Edit link": world.url}],
            "body": f'<a href="{world.url}">Open</a> and {world.url}.',
        },
    )

    _, viewer = assert_only_the_viewer_goes_without(
        world,
        "get",
        "api:automation:workflows:history",
        {"workflow_id": world.workflow.id},
    )
    result = viewer["results"][0]["node_histories"][0]["result"]
    assert '<a href=\\"\\">Open</a> and .' in json.dumps(result)
    assert '"Name": "first"' in json.dumps(result)


@pytest.mark.django_db
def test_the_last_test_of_a_step_gives_a_viewer_no_link(world):
    service = world.node.service
    service.sample_data = {"data": {"results": [{"Edit link": world.url}]}}
    service.save()

    assert_only_the_viewer_goes_without(
        world, "get", "api:automation:nodes:list", {"workflow_id": world.workflow.id}
    )


@pytest.mark.django_db
def test_a_link_copied_into_a_cell_gives_a_viewer_no_link(world):
    world.model.objects.filter(id=world.row.id).update(
        **{world.name.db_column: f"See {world.url}", world.city.db_column: "Alula"}
    )
    row = {"table_id": world.table.id, "row_id": world.row.id}

    _, viewer = assert_only_the_viewer_goes_without(world, "get", DB + "rows:item", row)
    assert viewer[world.name.db_column] == "See "
    assert viewer[world.city.db_column] == "Alula"

    # A database token from before they were a viewer.
    key = world.fixture.create_token(user=world.viewer, workspace=world.workspace)
    TokenPermission.objects.create(token=key, type="read")
    by_token = world.client.get(
        reverse(DB + "rows:item", kwargs=row), HTTP_AUTHORIZATION=f"Token {key.key}"
    )
    assert by_token.json()[world.city.db_column] == "Alula"
    assert not shows_the_link(by_token)


@pytest.mark.django_db
def test_no_formula_reads_the_link(world):
    """Such a field would be another one to hide."""

    formula = world.fixture.create_formula_field(
        table=world.table, name="Copy", formula="field('Edit link')"
    )

    assert formula.formula_type == "invalid", formula.formula_type


@pytest.mark.django_db
def test_an_unshared_grid_by_slug_gives_a_viewer_no_link(world):
    world.fixture.create_grid_view_field_option(world.grid, world.link, hidden=False)

    assert_only_the_viewer_goes_without(
        world, "get", DB + "views:public_info", {"slug": world.grid.slug}
    )


@pytest.mark.django_db
def test_a_notification_gives_a_viewer_no_link(world):
    for user in (world.member, world.viewer):
        NotificationHandler.create_direct_notification_for_users(
            "workspace_invitation_accepted",
            recipients=[user],
            data={"text": world.url},
            workspace=world.workspace,
        )

    assert_only_the_viewer_goes_without(
        world,
        "get",
        "api:notifications:list",
        {"workspace_id": world.workspace.id},
    )


# -- The filter ------------------------------------------------------------------


@pytest.mark.django_db
def test_only_links_into_a_workspace_of_the_viewer_go(world, data_fixture):
    elsewhere = data_fixture.create_form_view()
    other = build_row_edit_url("a", elsewhere, 1)
    # The first character of the signature: the last one holds two spare bits, so
    # changing "A" to "B" there leaves the signature as it was.
    signed, signature = world.url.rsplit(".", 1)
    forged = f"{signed}.{'B' if signature[0] == 'A' else 'A'}{signature[1:]}"
    value = {
        "mine": world.url,
        "list": [world.url, 1, None, {"deep": [world.url]}],
        "text": f"({world.url})",
        "encoded": world.url.replace("=", "%3D"),
        "other": other,
        "forged": forged,
        "empty": "",
    }

    assert without_edit_links(world.viewer, value) == {
        "list": [1, None, {"deep": []}],
        "text": "()",
        "other": other,
        "forged": forged,
        "empty": "",
    }
    assert without_edit_links(world.member, value) is value

    # A row of a user table can have the number of a viewer.
    visitor = UserSourceUser(None, None, world.viewer.id, "a", "a@example.com")
    assert without_edit_links(visitor, value) is value
    assert without_edit_links(None, value) is value


@pytest.mark.django_db
def test_the_filter_asks_once_for_many_links(world, django_assert_num_queries):
    rows = [
        {"link": build_row_edit_url(str(number), world.form, world.link.id)}
        for number in range(20)
    ]

    with django_assert_num_queries(3):
        assert without_edit_links(world.viewer, rows) == [{}] * 20


@pytest.mark.django_db
def test_a_text_made_to_look_like_links_takes_no_time(world):
    clean = EditLinkFilter(world.viewer).clean_text

    for text in ("http://" * 30_000, "eyJ2aWV3X3NsdWci" * 15_000, ".eJ" * 60_000):
        assert clean(text) == text


@pytest.mark.django_db
def test_a_link_in_the_trash_goes_as_well(world):
    ViewHandler().delete_view(world.admin, world.form)

    assert without_edit_links(world.viewer, [world.url]) == []


# -- An open window --------------------------------------------------------------


@pytest.fixture
def connected_world(data_fixture, api_client, monkeypatch, async_event_loop):
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    world = World(data_fixture, api_client)
    world.url = build_row_edit_url("cell", world.form, 1)
    return world


@pytest.mark.django_db(transaction=True)
@pytest.mark.websockets
def test_no_realtime_message_gives_a_viewer_the_link(connected_world):
    world = connected_world
    payload = {"type": "automation_node_updated", "node": {"sample": world.url}}

    async def received(token, user):
        socket = WebsocketCommunicator(
            application,
            f"ws/core/?jwt_token={token}",
            headers=[(b"origin", b"http://localhost")],
        )
        await socket.connect()
        assert (await socket.receive_json_from())["success"]
        await sync_to_async(broadcast_to_users)([user.id], payload)
        message = await socket.receive_json_from()
        await socket.disconnect()
        return message

    assert async_to_sync(received)(world.member_token, world.member) == payload
    assert async_to_sync(received)(world.viewer_token, world.viewer) == {
        "type": "automation_node_updated",
        "node": {},
    }
