"""Connecting Labib without a question: where it lands and what it may do there."""

import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.core.cache import cache
from django.urls import reverse

import pytest

from arabase.labib.models import LabibConnection
from arabase.mcp.connections.actions import ConnectMCPClientActionType
from arabase.mcp.tool_catalog import (
    GROUP_DATABASE_DELETE,
)
from arabase.views.app.handler import PageAppHandler
from arabase.views.models import HtmlPageView, PageApp
from jadawel.contrib.database.models import Database
from jadawel.core.action.registries import action_type_registry
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import Workspace
from jadawel.core.user.utils import generate_session_tokens_for_user
from tests.arabase.labib.helpers import PUBLIC_KEY, make_pass
from tests.jadawel.core.mcp.oauth.helpers import (
    REDIRECT_URI,
    authorize_query,
    cimd_client,
    fake_cimd_fetch,
    pkce_pair,
)
from tests.jadawel.core.mcp.test_mcp_streamable_http import _call, _post

pytestmark = pytest.mark.django_db
HTML = "<!doctype html><html><body>app</body></html>"


@pytest.fixture(autouse=True)
def labib(settings):
    cache.clear()
    settings.LABIB_PUBLIC_KEY = PUBLIC_KEY
    settings.LABIB_URL = "https://run.labib.bot"
    with patch(
        "jadawel.core.mcp.oauth.cimd.MCPMetadataFetcher.download", fake_cimd_fetch
    ):
        yield


class Labib:
    """The Labib app on someone's computer."""

    def __init__(self, client, api_client, settings):
        self.client, self.api, self.settings = client, api_client, settings
        self.client_id = cimd_client(client, client_name="Labib")
        self.auth = None

    def ask(self, redirect_uri=REDIRECT_URI, challenge=None, query=None, **claims):
        self.verifier, self.challenge = pkce_pair()
        query = query or authorize_query(self.client_id, self.challenge, redirect_uri)
        return self.api.post(
            reverse("api:arabase:labib"),
            {
                "labib_pass": make_pass(c=challenge or self.challenge, **claims),
                "query": query,
            },
            format="json",
        )

    def connect(self, **claims):
        response = self.ask(**claims)
        assert response.status_code == 200, response.json()
        redirect = urlparse(response.json()["redirect_url"])
        assert redirect.geturl().startswith(REDIRECT_URI)
        answer = parse_qs(redirect.query)
        assert answer["state"] == ["s1"]
        response = self.client.post(
            "/oauth/token/",
            {
                "grant_type": "authorization_code",
                "code": answer["code"][0],
                "redirect_uri": REDIRECT_URI,
                "client_id": self.client_id,
                "code_verifier": self.verifier,
                "resource": self.settings.MCP_RESOURCE_URL,
            },
        )
        assert response.status_code == 200, response.content
        self.answer = response.json()
        self.auth = self.answer["access_token"]
        return LabibConnection.objects.order_by("-id").first().endpoint

    def call(self, tool, **arguments):
        result = _post(_call(tool, arguments), auth=self.auth).json()["result"]
        assert not result.get("isError"), result
        return json.loads(result["content"][0]["text"])


@pytest.fixture
def app(client, api_client, settings):
    return Labib(client, api_client, settings)


def test_everything_is_set_up_at_once(app):
    endpoint = app.connect()
    workspace = Workspace.objects.get()
    assert endpoint.workspace == workspace
    assert workspace.name == "لبيب"
    assert Database.objects.get().name == "تطبيقاتي"
    assert endpoint.user.email == "noura@example.com"

    groups = {mcp_tool_registry.get(tool).group for tool in endpoint.allowed_tools}
    assert not groups & {GROUP_DATABASE_DELETE}
    names = {mcp_tool_registry.get(tool).name for tool in endpoint.allowed_tools}
    assert {"create_table", "create_rows", "create_page_view", "undo"} <= names
    assert not any(name.startswith("delete_") for name in names)


def test_the_agent_sees_that_one_database(app, data_fixture):
    user = data_fixture.create_user(email="noura@example.com")
    user.profile.email_verified = True
    user.profile.save()
    data_fixture.create_database_application(
        workspace=data_fixture.create_workspace(user=user), name="Payroll"
    )
    app.connect()
    assert "تطبيقاتي" in str(app.call("list_databases"))
    assert "Payroll" not in str(app.call("list_databases"))


def test_the_app_is_told_which_workspace_it_is(app, client, settings):
    workspace = app.connect().workspace
    named = {"id": workspace.id, "name": "لبيب"}
    assert app.answer["workspace"] == named
    assert app.answer["account"] == {"has_password": False}

    workspace.name = "My shop"
    workspace.save()
    renewed = client.post(
        "/oauth/token/",
        {
            "grant_type": "refresh_token",
            "refresh_token": app.answer["refresh_token"],
            "client_id": app.client_id,
            "resource": settings.MCP_RESOURCE_URL,
        },
    ).json()
    assert renewed["workspace"] == {**named, "name": "My shop"}


def test_a_first_password_needs_no_old_one_and_keeps_labib_connected(
    app,
    api_client,
    client,
    settings,
    mailoutbox,
    django_capture_on_commit_callbacks,
):
    user = app.connect().user
    token = generate_session_tokens_for_user(user)["access_token"]
    url = reverse("api:user:change_password")
    auth = {"HTTP_AUTHORIZATION": f"JWT {token}"}

    def change(**body):
        return api_client.post(url, body, format="json", **auth)

    assert change(new_password="short").status_code == 400
    mailoutbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert change(new_password="first-password-1").status_code == 204
    assert [mail.to for mail in mailoutbox] == [[user.email]]
    user.refresh_from_db()
    assert user.check_password("first-password-1")
    assert "تطبيقاتي" in str(app.call("list_databases"))
    renewed = client.post(
        "/oauth/token/",
        {
            "grant_type": "refresh_token",
            "refresh_token": app.answer["refresh_token"],
            "client_id": app.client_id,
            "resource": settings.MCP_RESOURCE_URL,
        },
    ).json()
    assert renewed["account"] == {"has_password": True}

    # From now on the old one is asked for, like everyone else's.
    for body in ({}, {"old_password": ""}, {"old_password": "wrong"}):
        refused = change(new_password="second-password-1", **body)
        assert refused.json()["error"] == "ERROR_INVALID_OLD_PASSWORD"


def test_in_english(app):
    app.connect(l="en")
    assert Workspace.objects.get().name == "Labib"
    assert Database.objects.get().name == "My apps"


def test_connecting_again_or_from_another_computer_keeps_the_place(
    app, client, api_client, settings
):
    first = app.connect()
    assert app.connect() == first
    second = Labib(client, api_client, settings).connect()
    assert second != first
    assert Workspace.objects.count() == 1
    assert Database.objects.count() == 1


def test_it_never_lands_among_other_work(app, data_fixture):
    user = data_fixture.create_user(email="noura@example.com")
    user.profile.email_verified = True
    user.profile.save()
    other = data_fixture.create_workspace(user=user, name="Work")
    # Named after Labib, but a colleague is in it too.
    shared = data_fixture.create_workspace(user=user, name="Labib")
    data_fixture.create_user_workspace(
        workspace=shared, user=data_fixture.create_user()
    )
    endpoint = app.connect()
    assert endpoint.workspace not in (other, shared)

    MCPEndpoint.objects.all().delete()
    endpoint.workspace.delete()
    own = data_fixture.create_workspace(user=user, name="labib ")
    assert app.connect().workspace == own


def test_one_connected_by_hand_before_moves_to_labibs_own_workspace(app, data_fixture):
    user = data_fixture.create_user(email="noura@example.com")
    user.profile.email_verified = True
    user.profile.save()
    work = data_fixture.create_workspace(user=user, name="Work")
    action_type_registry.get(ConnectMCPClientActionType.type).do(
        user, work, app.client_id, "Labib", [], [], True, False
    )
    endpoint = app.connect(l="en")
    assert endpoint.workspace != work
    assert endpoint.workspace.name == "Labib"
    # What was chosen by hand is left as it was.
    assert MCPEndpoint.objects.get(workspace=work).allowed_tools == []


def test_what_the_person_allowed_on_top_stays(app):
    endpoint = app.connect()
    delete = next(
        tool.type
        for tool in mcp_tool_registry.get_enabled_tools()
        if tool.group == GROUP_DATABASE_DELETE
    )
    action_type_registry.get(ConnectMCPClientActionType.type).do(
        endpoint.user,
        endpoint.workspace,
        app.client_id,
        "Labib",
        [delete],
        None,
        True,
        False,
    )
    assert delete in app.connect().allowed_tools
    assert len(MCPEndpoint.objects.get().allowed_tools) > 1


def test_a_pass_answers_only_its_own_request(app):
    response = app.ask(challenge="x" * 43)
    assert response.json()["error"] == "ERROR_LABIB_PASS_INVALID"
    query = authorize_query(app.client_id, app.challenge)
    twice = f"{query}&code_challenge={'x' * 43}"
    assert app.ask(query=twice).status_code == 400
    assert not Workspace.objects.exists()


@pytest.mark.parametrize(
    "redirect_uri, allowed",
    [
        ("https://run.labib.bot/apps/return", True),
        ("https://run.labib.bot.evil.example/apps/return", False),
        ("https://claude.ai/api/mcp/auth_callback", False),
    ],
)
def test_a_request_must_come_back_to_labib(app, client, redirect_uri, allowed):
    app.client_id = cimd_client(client, redirect_uri=redirect_uri)
    response = app.ask(redirect_uri=redirect_uri)
    assert response.status_code == (200 if allowed else 400), response.json()
    assert Workspace.objects.exists() is allowed


def _ask_for(table_id, rights=("read", "add")):
    return {
        "tables": [{"key": "a", "table_id": table_id, "rights": list(rights)}],
        "screens": [],
    }


@pytest.fixture
def built(app, data_fixture):
    """An app Labib's agent made, called as the tools do."""

    from arabase.mcp.page import services

    endpoint = app.connect()
    table = data_fixture.create_database_table(database=Database.objects.get())
    data_fixture.create_text_field(table=table, name="Name", primary=True)
    args = (endpoint.user, endpoint.workspace)
    result = services.create_page_view(
        *args, table.id, "App", html=HTML, endpoint=endpoint, app=_ask_for(table.id)
    )

    class Built:
        def __init__(self):
            self.endpoint, self.table, self.result = endpoint, table, result
            self.view = HtmlPageView.objects.get()

        def update(self, **values):
            return services.update_page_view(
                *args, self.view.id, endpoint=endpoint, **values
            )

    return Built()


def test_an_app_labib_makes_opens_at_once(built):
    assert built.result["app"]["needs_approval"] is False
    assert PageApp.objects.get().approved_by == built.endpoint.user
    more = _ask_for(built.table.id, ("read", "add", "edit"))
    result = built.update(html=HTML.replace("app", "app 2"), app=more)
    assert result["app"]["needs_approval"] is False
    assert result["app"]["approved"]["tables"][0]["rights"] == ["read", "add", "edit"]


@pytest.mark.parametrize("risk", ["public", "allow_external_resources"])
def test_an_app_that_reaches_outside_waits_for_the_person(built, risk):
    HtmlPageView.objects.update(**{risk: True})
    more = _ask_for(built.table.id, ("read", "add", "edit"))
    assert built.update(app=more)["app"]["needs_approval"] is True


def test_what_the_person_took_back_stays_with_them(built):
    user = built.endpoint.user
    PageAppHandler().withdraw(user, built.view)
    more = _ask_for(built.table.id)
    assert built.update(app=more)["app"]["needs_approval"] is True

    view = HtmlPageView.objects.get()
    approval = PageAppHandler().describe(user, view)["approval"]
    PageAppHandler().approve(user, view, approval["request_digest"])
    more = _ask_for(built.table.id, ("read", "add", "edit"))
    assert built.update(app=more)["app"]["needs_approval"] is False
