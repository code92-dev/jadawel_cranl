"""What acts for a viewer changes nothing either.

An assistant connected over MCP, with a key or by signing in, Sanad, and an interactive
page. All of them were set up while the person could still change things.
"""

from unittest.mock import patch

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

import pytest
from asgiref.sync import async_to_sync
from mcp.shared.memory import (
    create_connected_server_and_client_session as client_session,
)
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from arabase.sanad import runner
from arabase.sanad.models import SanadMessage
from arabase.views.app.handler import PageAppHandler
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.fields.utils.row_edit import build_row_edit_url
from jadawel.contrib.database.mcp.services import get_table_schema
from jadawel.contrib.database.search.handler import SearchHandler
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.cache import local_cache
from jadawel.core.mcp import JadawelMCPServer, current_endpoint
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import WorkspaceUser
from tests.arabase.viewer_world import World
from tests.jadawel.core.mcp.oauth.helpers import (
    authorize_query,
    cimd_client,
    consent_payload,
    enabled_tool_names,
    fake_cimd_fetch,
    obtain_tokens,
    pkce_pair,
)
from tests.jadawel.core.mcp.test_mcp_streamable_http import LIST, _call, _post

READING = {
    "list_databases",
    "list_tables",
    "get_table_schema",
    "list_table_rows",
    "list_page_views",
    "get_page_view",
    "list_page_view_revisions",
}


@pytest.fixture
def world(data_fixture, api_client):
    world = World(data_fixture, api_client)
    # Some of these tests commit, and would call its address.
    world.webhook.delete()
    return world


@pytest.fixture
def copied_link(world):
    """The edit link of a row in a cell where somebody pasted it."""

    link = build_row_edit_url("cell", world.form, 1)
    world.model.objects.filter(id=world.row.id).update(
        **{world.city.db_column: f"See {link}"}
    )
    return link


@pytest.mark.django_db
def test_no_assistant_of_a_viewer_reads_an_edit_link(world, copied_link):
    def read(user):
        endpoint = world.fixture.create_mcp_endpoint(
            user=user, workspace=world.workspace
        )
        answer = call(endpoint, "list_table_rows", table_id=world.table.id)
        return answer.content[0].text

    assert copied_link in read(world.member)
    seen = read(world.viewer)
    assert "edit_token" not in seen
    assert '"City": "See "' in seen


@pytest.mark.django_db(transaction=True)
def test_sanad_reads_no_edit_link_for_a_viewer(
    world, api_client, copied_link, sanad_inline
):
    def told(token):
        given = []
        steps = [("list_table_rows", {"table_id": world.table.id}), "Done"]
        with patch(
            "arabase.sanad.agent._result_refs", side_effect=lambda r: given.append(r)
        ):
            ask_sanad(world, api_client, token, steps)
        return str(given)

    assert copied_link in told(world.member_token)
    seen = told(world.viewer_token)
    assert "'City': 'See '" in seen
    assert "edit_token" not in seen


# -- MCP -----------------------------------------------------------------------


@pytest.mark.django_db
def test_the_schema_of_many_tables_asks_once_for_the_hidden_fields(world):
    tables = [world.table]
    for _ in range(4):
        table = world.fixture.create_database_table(database=world.database)
        world.fixture.create_text_field(table=table, name="Name", primary=True)
        tables.append(table)
    links = [
        FieldHandler().create_field(
            world.admin, table, "form_view_edit_row", name="Edit link"
        )
        for table in tables[:2]
    ]
    link_ids = {link.id for link in links}

    def ask(user, tables):
        local_cache.clear()
        with CaptureQueriesContext(connection) as captured:
            schemas = get_table_schema(
                user, world.workspace, [table.id for table in tables]
            )
        fields = {field["id"] for schema in schemas for field in schema["fields"]}
        return len(captured), fields

    # The first call fills the cache of the content types.
    ask(world.viewer, tables)
    (few, _), (many, seen) = ask(world.viewer, tables[:2]), ask(world.viewer, tables)
    assert many == few
    assert not seen & link_ids
    assert link_ids <= ask(world.member, tables)[1]


def with_client(endpoint, ask):
    async def inner():
        async with client_session(JadawelMCPServer()._mcp_server) as client:
            return await ask(client)

    endpoint = MCPEndpoint.objects.select_related("user__profile", "workspace").get(
        id=endpoint.id
    )
    token = current_endpoint.set(endpoint)
    try:
        return async_to_sync(inner)()
    finally:
        current_endpoint.reset(token)
        local_cache.clear()


def tool_names(endpoint):
    listed = with_client(endpoint, lambda client: client.list_tools())
    return {tool.name for tool in listed.tools}


def call(endpoint, name, **arguments):
    return with_client(endpoint, lambda client: client.call_tool(name, arguments))


@pytest.mark.django_db
def test_an_mcp_address_from_before_only_reads(world):
    endpoint = world.fixture.create_mcp_endpoint(
        user=world.member, workspace=world.workspace
    )
    rows = {"table_id": world.table.id, "rows": [{"Name": "new"}]}
    assert "create_rows" in tool_names(endpoint)
    assert call(endpoint, "create_rows", **rows).isError is False
    assert world.model.objects.count() == 3

    world.set_role(world.member, "VIEWER")

    assert tool_names(endpoint) == READING
    listed = call(endpoint, "list_table_rows", table_id=world.table.id)
    assert listed.isError is False
    assert "second" in listed.content[0].text
    for name, arguments in {
        "create_rows": rows,
        "delete_rows": {"table_id": world.table.id, "row_ids": [world.row.id]},
        "undo": {},
        "redo": {},
    }.items():
        assert call(endpoint, name, **arguments).isError is True, name
    assert world.model.objects.count() == 3

    # It is about the role they have now.
    world.set_role(world.member, "MEMBER")
    assert "create_rows" in tool_names(endpoint)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name",
    ["create_rows", "update_rows", "delete_rows", "create_table", "delete_fields"],
)
def test_a_tool_is_refused_by_the_rights_of_the_person_as_well(world, name):
    """The tools aren't only left out of the list; past it they refuse too."""

    endpoint = world.fixture.create_mcp_endpoint(
        user=world.viewer, workspace=world.workspace
    )
    tool = mcp_tool_registry.get(name)
    arguments = {
        "create_rows": {"table_id": world.table.id, "rows": [{"Name": "new"}]},
        "update_rows": {
            "table_id": world.table.id,
            "rows": [{"id": world.row.id, "Name": "changed"}],
        },
        "delete_rows": {"table_id": world.table.id, "row_ids": [world.row.id]},
        "create_table": {
            "database_id": world.database.id,
            "name": "New",
            "fields": [{"name": "Name", "type": "text"}],
        },
        "delete_fields": {"field_ids": [world.city.id]},
    }[name]

    with pytest.raises(Exception, match="(?i)permission|right"):
        mcp_tool_registry.call_sync(tool, endpoint, tool.input_schema(**arguments))

    assert world.value() == "first"
    assert world.model.objects.count() == 2
    assert Field.objects.filter(id=world.city.id).exists()


@pytest.mark.django_db(transaction=True)
def test_a_connection_made_by_signing_in_only_reads(world, client, api_client):
    with patch(
        "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download", fake_cimd_fetch
    ):
        tokens = obtain_tokens(client, api_client, world.member_token, world.workspace)

        def names():
            response = _post(LIST, tokens["access_token"])
            return {tool["name"] for tool in response.json()["result"]["tools"]}

        def create():
            body = _call(
                "create_rows",
                {"table_id": world.table.id, "rows": [{"Name": "new"}]},
            )
            return _post(body, tokens["access_token"]).json()["result"]["isError"]

        assert "create_rows" in names()
        assert create() is False

        world.set_role(world.member, "VIEWER")

        assert names() == READING
        assert create() is True
    assert world.model.objects.count() == 3


@pytest.mark.django_db
def test_a_viewer_connects_an_assistant_that_reads(world, client, api_client):
    with patch(
        "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download", fake_cimd_fetch
    ):
        client_id = cimd_client(client)
        query = authorize_query(client_id, pkce_pair()[1])
        auth = {"HTTP_AUTHORIZATION": f"JWT {world.viewer_token}"}
        consent = reverse("api:arabase:mcp_oauth_consent")

        info = api_client.get(consent, {"query": query}, **auth).json()
        assert {
            workspace["id"]: workspace["read_only"] for workspace in info["workspaces"]
        } == {world.workspace.id: True}

        def approve(tools):
            return api_client.post(
                consent,
                consent_payload(query, world.workspace, tools),
                format="json",
                **auth,
            )

        refused = approve(enabled_tool_names())
        assert refused.json()["error"] == "ERROR_MCP_TOOLS_NOT_AVAILABLE"
        assert approve(sorted(READING)).status_code == 200

    endpoint = MCPEndpoint.objects.get()
    assert tool_names(endpoint) == READING

    listed = api_client.get(reverse("api:arabase:mcp_connections"), **auth).json()
    assert [connection["read_only"] for connection in listed["connections"]] == [True]
    item = reverse("api:arabase:mcp_connection", kwargs={"connection_id": endpoint.id})
    more = {"allowed_tools": ["list_tables", "create_rows"]}
    fewer = {"allowed_tools": ["list_tables"]}
    response = api_client.patch(item, more, format="json", **auth)
    assert response.json()["error"] == "ERROR_MCP_TOOLS_NOT_AVAILABLE"
    assert api_client.patch(item, fewer, format="json", **auth).status_code == 200
    assert api_client.delete(item, **auth).status_code == 204


# -- Sanad ---------------------------------------------------------------------


def ask_sanad(world, api_client, token, steps):
    """
    Has Sanad play the steps: a text to answer with, the calls of tools, or something
    to run before the next one. Returns the actions of the turn and what the model was
    told about the person.
    """

    remaining = list(steps)
    instructions = []

    def respond(messages, info):
        instructions.append(info.instructions or "")
        while callable(remaining[0]):
            remaining.pop(0)()
        step = remaining.pop(0)
        if isinstance(step, str):
            return ModelResponse(parts=[TextPart(step)])
        name, arguments = step
        return ModelResponse(parts=[ToolCallPart(name, arguments)])

    auth = {"HTTP_AUTHORIZATION": f"JWT {token}"}
    model = "openai/test-model"
    with (
        patch("arabase.sanad.agent.get_available_models", return_value=[model]),
        patch(
            "arabase.sanad.agent.build_ai_model", return_value=FunctionModel(respond)
        ),
    ):
        chats = reverse(
            "api:arabase:sanad_chats", kwargs={"workspace_id": world.workspace.id}
        )
        chat = api_client.post(chats, **auth)
        assert chat.status_code == 200, chat.content
        messages = reverse(
            "api:arabase:sanad_messages", kwargs={"chat_id": chat.json()["id"]}
        )
        sent = api_client.post(messages, {"content": "Go"}, format="json", **auth)
        assert sent.status_code < 300, sent.content
    actions = SanadMessage.objects.order_by("-id").first().actions
    return [(action["tool"], action["ok"]) for action in actions], instructions[0]


@pytest.fixture
def sanad_inline(world, monkeypatch):
    monkeypatch.setattr(runner, "RUN_INLINE", True)
    # Sanad is open to staff only, which gives no rights in a workspace.
    for user in (world.member, world.viewer):
        user.is_staff = True
        user.save()


@pytest.mark.django_db(transaction=True)
def test_sanad_reads_for_a_viewer_and_changes_nothing(world, api_client, sanad_inline):
    row = {"table_id": world.table.id, "rows": [{"Name": "new"}]}

    actions, told = ask_sanad(
        world,
        api_client,
        world.viewer_token,
        [
            ("list_table_rows", {"table_id": world.table.id}),
            ("create_rows", row),
            ("create_table", {"database_id": world.database.id, "name": "New"}),
            "Done",
        ],
    )

    assert actions[0] == ("list_table_rows", True)
    assert actions[1] == ("create_rows", False)
    assert actions[2] == ("create_table", False)
    assert "Viewer role" in told
    assert world.model.objects.count() == 2

    _, told = ask_sanad(world, api_client, world.member_token, ["Hello"])
    assert "Viewer role" not in told


@pytest.mark.django_db(transaction=True)
def test_sanad_stops_when_the_person_becomes_a_viewer(world, api_client, sanad_inline):
    row = {"table_id": world.table.id, "rows": [{"Name": "new"}]}

    def demote():
        # In another request, so the cache of this thread hears nothing of it.
        WorkspaceUser.objects.filter(user=world.member).update(permissions="VIEWER")

    actions, _ = ask_sanad(
        world,
        api_client,
        world.member_token,
        [
            ("create_rows", row),
            demote,
            ("create_rows", row),
            "Done",
        ],
    )

    assert actions == [("create_rows", True), ("create_rows", False)]
    assert world.model.objects.count() == 3


# -- interactive pages ---------------------------------------------------------


@pytest.mark.django_db
def test_an_approved_page_does_not_let_a_viewer_write(world, monkeypatch):
    monkeypatch.setattr(SearchHandler, "can_use_full_text_search", lambda table: False)
    html = "<!doctype html><html><body>v1</body></html>"
    view = ViewHandler().create_view(
        world.admin, world.table, "html_page", name="App", html=html
    )
    PageAppHandler().request(
        world.admin,
        view,
        {
            "tables": [
                {
                    "key": "people",
                    "table_id": world.table.id,
                    "rights": ["read", "add", "edit"],
                }
            ],
            "screens": [{"key": "home", "title": "Home"}],
        },
        via="mcp",
    )

    def app(token, method, path="", body=None):
        return getattr(world.client, method)(
            f"/api/arabase/pages/{view.id}/app/{path}",
            body,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token}",
        )

    state = app(world.admin_token, "get").json()
    digest = {"request_digest": state["approval"]["request_digest"]}
    refused = app(world.viewer_token, "post", "approve/", digest)
    assert refused.status_code in (401, 403), refused.content
    assert app(world.admin_token, "post", "approve/", digest).status_code == 200
    document = app(world.admin_token, "get").json()["content_digest"]

    def rows(token, method, path="", body=None):
        path = f"tables/people/rows/{path}?document={document}"
        return app(token, method, path, body)

    listed = rows(world.viewer_token, "post", "list/", {})
    assert listed.status_code == 200, listed.content
    row = listed.json()["rows"][0]
    create = {"values": {"Name": "changed"}, "request_id": "request-0001"}
    change = {**create, "version": row["version"], "request_id": "request-0002"}

    for token, allowed in ((world.viewer_token, False), (world.member_token, True)):
        created = rows(token, "post", body=create)
        changed = rows(token, "patch", f"{row['id']}/", change)
        assert (created.status_code < 300) is allowed, created.content
        assert (changed.status_code < 300) is allowed, changed.content
        assert world.model.objects.count() == (3 if allowed else 2)

    table = app(world.viewer_token, "get").json()["runtime"]["tables"]["people"]
    assert table["can"] == {"read": True, "add": False, "edit": False}

    # Withdrawing is a change as well.
    withdrawn = app(world.viewer_token, "post", "withdraw/")
    assert withdrawn.status_code in (401, 403), withdrawn.content
