"""Hidden fields stay hidden from a table guest outside the grid's own endpoints.

The link to a private view, the MCP tools and the notifications each have their own way
of reading rows (docs/TABLE_LEVEL_ACCESS_PLAN.md).
"""

import json

from django.shortcuts import reverse

import pytest
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from arabase.mcp.page import services as page_services
from arabase.mcp.protection.models import MCPProtectedField
from arabase.sanad.tools import SanadEndpoint, get_sanad_tools
from arabase.sanad.tools import page as sanad_page
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from arabase.views.view_types import HtmlPageViewType
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.mcp import services
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.mcp.registries import mcp_tool_registry
from jadawel.core.models import WorkspaceUser
from jadawel.core.notifications.models import NotificationRecipient
from jadawel.ws.registries import page_registry

SECRET = "zzsecret"


class Setup:
    """A granted table whose link and formula read out of a table that isn't."""

    def __init__(self, data_fixture, level=TableAccessLevel.EDITOR):
        self.admin, self.admin_token = data_fixture.create_user_and_token()
        self.workspace = data_fixture.create_workspace(user=self.admin)
        self.database = data_fixture.create_database_application(
            workspace=self.workspace
        )
        self.table = data_fixture.create_database_table(database=self.database)
        self.secret_table = data_fixture.create_database_table(database=self.database)
        self.name = data_fixture.create_text_field(
            table=self.table, name="Name", primary=True
        )
        self.secret_name = data_fixture.create_text_field(
            table=self.secret_table, name="Name", primary=True
        )
        self.link = self.create_field(
            "link_row", name="Link", link_row_table=self.secret_table
        )
        self.formula = self.create_field(
            "formula", name="Formula", formula="join(lookup('Link', 'Name'), ',')"
        )
        secret_row = RowHandler().create_row(
            self.admin, self.secret_table, {f"field_{self.secret_name.id}": SECRET}
        )
        self.row = RowHandler().create_row(
            self.admin,
            self.table,
            {
                f"field_{self.name.id}": "first",
                f"field_{self.link.id}": [secret_row.id],
            },
        )
        self.guest, self.token = data_fixture.create_user_and_token()
        self.workspace_user = data_fixture.create_user_workspace(
            workspace=self.workspace,
            user=self.guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        )
        TableGrant.objects.create(
            workspace_user=self.workspace_user, table=self.table, level=level
        )

    def create_field(self, type_name, **values):
        return FieldHandler().create_field(self.admin, self.table, type_name, **values)


# -- private views by slug -----------------------------------------------------


PUBLIC_URLS = [
    "api:database:views:grid:public_rows",
    "api:database:views:public_info",
    "api:database:views:grid:public-field-aggregations",
]


def _get(api_client, url_name, view, token=None, view_token=None):
    headers = {}
    if token:
        headers["HTTP_AUTHORIZATION"] = f"JWT {token}"
    if view_token:
        headers["HTTP_JADAWEL_VIEW_AUTHORIZATION"] = f"JWT {view_token}"
    return api_client.get(reverse(url_name, kwargs={"slug": view.slug}), **headers)


@pytest.fixture
def view_setup(data_fixture):
    setup = Setup(data_fixture)
    setup.view = data_fixture.create_grid_view(
        table=setup.table, create_options=False, public=False
    )
    for field in (setup.name, setup.formula):
        data_fixture.create_grid_view_field_option(
            setup.view, field, hidden=False, aggregation_raw_type="unique_count"
        )
    return setup


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", PUBLIC_URLS)
def test_a_guest_cannot_open_a_private_view_by_its_slug(
    api_client, view_setup, url_name
):
    view = view_setup.view

    assert _get(api_client, url_name, view, view_setup.admin_token).status_code == (
        HTTP_200_OK
    )
    response = _get(api_client, url_name, view, view_setup.token)
    assert response.status_code == HTTP_404_NOT_FOUND
    assert SECRET not in response.content.decode()

    # Whoever isn't restricted in the table keeps what a member can do.
    TableGrant.objects.create(
        workspace_user=view_setup.workspace_user,
        table=view_setup.secret_table,
        level=TableAccessLevel.VIEWER,
    )
    assert _get(api_client, url_name, view, view_setup.token).status_code == (
        HTTP_200_OK
    )


@pytest.mark.django_db
@pytest.mark.parametrize("url_name", PUBLIC_URLS)
def test_a_guest_opens_a_public_view_like_any_visitor(api_client, view_setup, url_name):
    view = view_setup.view
    view.public = True
    view.save()

    visitor = _get(api_client, url_name, view)
    assert visitor.status_code == HTTP_200_OK
    guest = _get(api_client, url_name, view, view_setup.token)
    assert guest.status_code == HTTP_200_OK
    assert guest.json() == visitor.json()

    # Being in the workspace is no way around the password either.
    view.set_password("password")
    view.save()
    view_token = ViewHandler().encode_public_view_token(view)
    assert _get(api_client, url_name, view, view_setup.token).status_code == (
        HTTP_401_UNAUTHORIZED
    )
    assert (
        _get(api_client, url_name, view, view_setup.token, view_token).json()
        == visitor.json()
    )
    assert _get(api_client, url_name, view, view_setup.admin_token).status_code == (
        HTTP_200_OK
    )


@pytest.mark.django_db
def test_a_guest_listens_to_public_views_only(view_setup):
    page, view = page_registry.get("view"), view_setup.view

    assert page.can_add(view_setup.admin, None, view.slug)
    assert not page.can_add(view_setup.guest, None, view.slug)

    view.public = True
    view.save()
    assert page.can_add(view_setup.guest, None, view.slug)


# -- MCP -----------------------------------------------------------------------


@pytest.fixture
def mcp_setup(data_fixture):
    """The endpoint dates from when the guest was a full member."""

    setup = Setup(data_fixture)
    workspace_user = WorkspaceUser.objects.filter(id=setup.workspace_user.id)
    workspace_user.update(permissions="ADMIN")
    setup.endpoint = data_fixture.create_mcp_endpoint(
        user=setup.guest, workspace=setup.workspace
    )
    workspace_user.update(permissions=WORKSPACE_USER_PERMISSION_GUEST)
    return setup


def _assert_nothing_hidden(result):
    text = json.dumps(result, default=str)
    for token in (SECRET, '"Link"', '"Formula"'):
        assert token not in text


@pytest.mark.django_db
def test_mcp_reads_leave_hidden_fields_out(mcp_setup):
    setup = mcp_setup
    guest = (setup.guest, setup.workspace)
    admin = (setup.admin, setup.workspace)

    schema = services.get_table_schema(*guest, [setup.table.id])
    _assert_nothing_hidden(schema)
    assert [field["name"] for field in schema[0]["fields"]] == ["Name"]

    rows = services.list_rows(*guest, setup.table.id)
    _assert_nothing_hidden(rows)
    assert rows["results"][0]["Name"] == "first"

    # Nor does a search tell whether a hidden value matches.
    assert services.list_rows(*admin, setup.table.id, search=SECRET)["count"] == 1
    assert services.list_rows(*guest, setup.table.id, search=SECRET)["count"] == 0
    assert services.list_rows(*guest, setup.table.id, search="first")["count"] == 1

    names = {
        field["name"]
        for field in services.get_table_schema(*admin, [setup.table.id])[0]["fields"]
    }
    assert names == {"Name", "Link", "Formula"}
    assert services.list_rows(*admin, setup.table.id)["results"][0]["Formula"] == SECRET


@pytest.mark.django_db
def test_mcp_writes_leave_hidden_fields_out(mcp_setup):
    setup = mcp_setup
    guest = (setup.guest, setup.workspace, setup.table.id)

    _assert_nothing_hidden(services.create_rows(*guest, [{"Name": "new"}]))
    updated = services.update_rows(*guest, [{"id": setup.row.id, "Name": "changed"}])
    _assert_nothing_hidden(updated)
    assert updated[0]["Name"] == "changed"

    # A hidden field answers like one that doesn't exist, and isn't listed either.
    for write in (
        lambda: services.create_rows(*guest, [{"Link": []}]),
        lambda: services.update_rows(*guest, [{"id": setup.row.id, "Link": []}]),
    ):
        with pytest.raises(ValueError) as error:
            write()
        assert str(error.value) == (
            "Unknown field name 'Link'. Available fields: ['Name']"
        )

    # The update didn't clear what the guest can't see.
    row = services.list_rows(setup.admin, setup.workspace, setup.table.id)["results"]
    assert row[0]["Formula"] == SECRET


@pytest.mark.django_db
def test_page_view_tools_leave_hidden_fields_out(mcp_setup):
    setup = mcp_setup
    view = ViewHandler().create_view(
        setup.admin, setup.table, HtmlPageViewType.type, name="Page", html="<p></p>"
    )

    result = page_services.get_page_view(
        setup.guest, setup.workspace, view.id, endpoint=setup.endpoint
    )
    _assert_nothing_hidden(result)
    assert result["row_sample"][0]["Name"] == "first"
    assert SECRET in str(
        page_services.get_page_view(
            setup.admin, setup.workspace, view.id, endpoint=setup.endpoint
        )
    )

    # Sanad has its own version of the tool.
    args = sanad_page.GetPageViewInput(view_id=view.id)
    _assert_nothing_hidden(sanad_page.get_page_view(setup.endpoint, args))


@pytest.mark.django_db
@pytest.mark.parametrize("protected", ["secret_name", "link"])
def test_protected_hidden_fields_do_not_block_the_row_tools(mcp_setup, protected):
    """Masking requires every protected field in the rows, but these aren't there."""

    setup = mcp_setup
    MCPProtectedField.objects.create(
        policy=setup.endpoint.arabase_protection_policy, field=getattr(setup, protected)
    )

    def call(tool_name, **arguments):
        tool = mcp_tool_registry.get(tool_name)
        args = tool.input_schema(table_id=setup.table.id, **arguments)
        result = mcp_tool_registry.call_sync(tool, setup.endpoint, args)
        _assert_nothing_hidden(result)
        return result

    assert call("list_table_rows")["results"][0]["Name"] == "first"
    assert call("create_rows", rows=[{"Name": "new"}])[0]["Name"] == "new"
    rows = [{"id": setup.row.id, "Name": "changed"}]
    assert call("update_rows", rows=rows)[0]["Name"] == "changed"


# -- notifications -------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["collaborator", "mention"])
def test_notifications_do_not_name_a_row_by_a_hidden_primary_field(data_fixture, kind):
    setup = Setup(data_fixture)
    FieldHandler().change_primary_field(setup.admin, setup.table, setup.formula)
    member = data_fixture.create_user(workspace=setup.workspace)
    # A guest who may not open the table at all.
    stranger = data_fixture.create_user()
    data_fixture.create_user_workspace(
        workspace=setup.workspace,
        user=stranger,
        permissions=WORKSPACE_USER_PERMISSION_GUEST,
    )
    users = (member, setup.guest, stranger)
    if kind == "collaborator":
        field = setup.create_field(
            "multiple_collaborators", name="Who", notify_user_when_added=True
        )
        value = [{"id": user.id} for user in users]
    else:
        field = setup.create_field(
            "long_text", name="Notes", long_text_enable_rich_text=True
        )
        value = " ".join(f"@{user.id}" for user in users)

    RowHandler().update_rows(
        setup.admin, setup.table, [{"id": setup.row.id, f"field_{field.id}": value}]
    )

    row_names = {
        recipient.recipient_id: recipient.notification.data["row_name"]
        for recipient in NotificationRecipient.objects.select_related("notification")
    }
    neutral = f"unnamed row {setup.row.id}"
    assert row_names == {
        member.id: SECRET,
        setup.guest.id: neutral,
        stranger.id: neutral,
    }


@pytest.mark.django_db
def test_notifications_name_the_row_by_a_visible_primary_field(data_fixture):
    setup = Setup(data_fixture)
    field = setup.create_field(
        "multiple_collaborators", name="Who", notify_user_when_added=True
    )

    RowHandler().update_rows(
        setup.admin,
        setup.table,
        [{"id": setup.row.id, f"field_{field.id}": [{"id": setup.guest.id}]}],
    )

    recipient = NotificationRecipient.objects.get(recipient=setup.guest)
    assert recipient.notification.data["row_name"] == "first"


# -- Sanad's form tool --------------------------------------------------------


@pytest.mark.django_db
def test_sanad_reads_a_form_to_a_guest_without_its_hidden_fields(data_fixture):
    setup = Setup(data_fixture)
    phone = setup.create_field("text", name="Phone")
    form = data_fixture.create_form_view(table=setup.table)
    for field in (setup.name, setup.link):
        data_fixture.create_form_view_field_option(form, field, enabled=True)
    option = data_fixture.create_form_view_field_option(
        form, phone, enabled=True, show_when_matching_conditions=True
    )
    data_fixture.create_form_view_field_options_condition(
        field_option=option, field=setup.link, type="link_row_has", value="1"
    )
    tool = next(tool for tool in get_sanad_tools() if tool.name == "get_form")

    def read(user):
        endpoint = SanadEndpoint(user=user, workspace=setup.workspace)
        return tool.call(endpoint, {"view_id": form.id})

    for_admin = read(setup.admin)
    assert "Link" in json.dumps(for_admin)
    assert "Formula" in json.dumps(for_admin)

    for_guest = read(setup.guest)
    assert {question["field_name"] for question in for_guest["questions"]} == {
        "Name",
        "Phone",
    }
    assert for_guest["not_asked"] == []
    assert all(question["show_when"] == [] for question in for_guest["questions"])
