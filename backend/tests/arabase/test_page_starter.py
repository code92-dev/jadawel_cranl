"""The example app a person can put in an empty page."""

import json
import re

import pytest

from arabase.page_starter.service import NAMES_BLOCK, STARTER, load_starter
from arabase.sanad.tools.page import check_page_html
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from arabase.views.models import HtmlPageView
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.views.handler import ViewHandler


@pytest.fixture
def page(data_fixture):
    user, token = data_fixture.create_user_and_token()
    table = data_fixture.create_database_table(user=user)
    view = ViewHandler().create_view(user, table, "html_page", name="App", html="")
    view.token = token
    view.owner = user
    return view


def start(api_client, view, language="ar", token=None):
    return api_client.post(
        f"/api/arabase/pages/{view.id}/starter/",
        {"language": language},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {token or view.token}",
    )


def app_call(api_client, view, method, path, body=None):
    return getattr(api_client, method)(
        f"/api/arabase/pages/{view.id}/app/{path}",
        body,
        format="json",
        HTTP_AUTHORIZATION=f"JWT {view.token}",
    )


def test_the_app_and_its_sample_data_agree():
    html = STARTER.with_suffix(".html").read_text(encoding="utf-8")
    languages = load_starter()["languages"]

    # The file works as it stands, with the Arabic names.
    assert json.loads(NAMES_BLOCK.search(html)[2]) == languages["ar"]["names"]
    shape = {key: set(value) for key, value in languages["ar"]["names"].items()}
    assert shape == {key: set(value) for key, value in languages["en"]["names"].items()}
    # Every screen the app opens is one it asks for; others would do nothing.
    screens = set(re.findall(r"key: '(\w+)', title", html))
    screens |= set(re.findall(r"\bgo\('(\w+)'", html))
    for texts in languages.values():
        assert set(texts["screens"]) == screens
        assert len(texts["customers"]) == len(languages["ar"]["customers"])
    problems = check_page_html(html, set(), False)
    assert problems == [], problems


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["ar", "en"])
def test_it_makes_the_tables_and_only_asks_for_rights(api_client, page, language):
    pytest.importorskip("arabase.views.app.handler")

    response = start(api_client, page, language)

    assert response.status_code == 200, response.json()
    texts = load_starter()["languages"][language]
    names = texts["names"]
    customers, invoices = Table.objects.filter(
        id__in=[table["id"] for table in response.json()]
    ).order_by("id")
    assert [customers.name, invoices.name] == list(texts["tables"].values())
    assert customers.database_id == page.table.database_id
    model = invoices.get_model(attribute_names=True)
    assert model.objects.count() == 19

    page.refresh_from_db()
    assert names["invoice"]["amount"] in page.html
    state = app_call(api_client, page, "get", "").json()
    assert state["runtime"]["reason"] == "not_approved"
    assert state["runtime"]["tables"] == {}
    path = f"tables/customers/rows/list/?document={state['content_digest']}"
    listed = app_call(api_client, page, "post", path, {})
    assert listed.json()["code"] == "not_approved"


@pytest.mark.django_db
def test_once_approved_the_app_finds_all_it_looks_for(api_client, page):
    pytest.importorskip("arabase.views.app.handler")
    start(api_client, page, "en")
    state = app_call(api_client, page, "get", "").json()
    app_call(
        api_client,
        page,
        "post",
        "approve/",
        {
            "requested_version": 1,
            "content_digest": state["content_digest"],
        },
    )

    runtime = app_call(api_client, page, "get", "").json()["runtime"]

    assert runtime["can_save"] is True
    names = load_starter()["languages"]["en"]["names"]
    for key, wanted in (("customers", "customer"), ("invoices", "invoice")):
        fields = {field["name"]: field for field in runtime["tables"][key]["fields"]}
        assert set(names[wanted].values()) <= set(fields)
    link = fields[names["invoice"]["customer"]]
    assert link["linkTable"] == "customers"

    def rows(filters):
        path = f"tables/invoices/rows/list/?document={state['content_digest']}"
        return app_call(api_client, page, "post", path, {"filters": filters}).json()

    paid = names["status"]["paid"]
    status = {"field": "Status", "op": "equal", "value": paid}
    assert rows([])["count"] == 19
    assert rows([status])["count"] == 12
    # The sample always has a late invoice to show.
    late = {"field": "Due date", "op": "lower_than", "value": "2999-01-01"}
    assert rows([late])["count"] == 19


@pytest.mark.django_db
def test_it_never_writes_over_a_page_and_never_twice(api_client, page):
    pytest.importorskip("arabase.views.app.handler")
    assert start(api_client, page).status_code == 200
    tables = Table.objects.count()

    again = start(api_client, page)

    assert again.status_code == 400
    assert again.json()["error"] == "ERROR_PAGE_NOT_EMPTY"
    assert Table.objects.count() == tables


@pytest.mark.django_db
def test_a_taken_table_name_gets_a_number(api_client, page, data_fixture):
    pytest.importorskip("arabase.views.app.handler")
    data_fixture.create_database_table(database=page.table.database, name="Customers")
    names = [table["name"] for table in start(api_client, page, "en").json()]
    assert names == ["Customers 2", "Invoices"]


@pytest.mark.django_db
def test_who_may_not_make_tables_cannot_use_it(api_client, page, data_fixture):
    pytest.importorskip("arabase.views.app.handler")
    stranger, stranger_token = data_fixture.create_user_and_token()
    guest, guest_token = data_fixture.create_user_and_token()
    member = data_fixture.create_user_workspace(
        workspace=page.table.database.workspace,
        user=guest,
        permissions=WORKSPACE_USER_PERMISSION_GUEST,
    )
    TableGrant.objects.create(
        workspace_user=member, table=page.table, level=TableAccessLevel.EDITOR
    )
    tables = Table.objects.count()

    for token in (stranger_token, guest_token):
        assert start(api_client, page, token=token).status_code in (400, 401, 403, 404)

    assert Table.objects.count() == tables
    assert HtmlPageView.objects.get(id=page.id).html == ""
