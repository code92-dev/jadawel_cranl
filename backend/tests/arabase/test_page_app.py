"""Interactive pages: asking, approving, reading and saving, and the ways round it.

A page is code written by an assistant or by any member, and it runs in the window
of whoever opens it. So most of these tests are attempts to make it do more than
the person who approved it meant, or than the person looking at it may do.
"""

import json
from unittest.mock import patch

from django.db import connection, transaction
from django.shortcuts import reverse
from django.test.utils import CaptureQueriesContext

import pytest

from arabase.mcp.page import services as mcp
from arabase.mcp.protection.models import MCPProtectedField, MCPProtectionPolicy
from arabase.sanad.tools import page as sanad
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from arabase.views.app import access as access_module
from arabase.views.app import handler as handler_module
from arabase.views.app.access import PersonAccess, person_access
from arabase.views.app.exceptions import (
    InvalidPageAppManifest,
    PageAppApprovalRefused,
)
from arabase.views.app.handler import PageAppHandler
from arabase.views.app.manifest import clean_manifest
from arabase.views.handler import HtmlPageRevisionHandler
from arabase.views.models import HtmlPageView, PageApp, PageAppWrite
from arabase.views.view_types import HtmlPageViewType
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.search.handler import SearchHandler
from jadawel.contrib.database.views.actions import UpdateViewActionType
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.action.handler import ActionHandler
from jadawel.core.models import WorkspaceUser
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.user.utils import generate_session_tokens_for_user

pytestmark = pytest.mark.django_db

V1 = "<!doctype html><html><body>v1</body></html>"
V2 = "<!doctype html><html><body>v2</body></html>"
EVIL = "<!doctype html><html><body>evil</body></html>"


class Shop:
    """A page with Customers and Invoices, and the people around it."""

    def __init__(self, data_fixture, api_client):
        self.fixture = data_fixture
        self.client = api_client
        self.admin, self.token = data_fixture.create_user_and_token(first_name="Noura")
        self.workspace = data_fixture.create_workspace(user=self.admin)
        self.database = data_fixture.create_database_application(
            workspace=self.workspace
        )
        self.customers = data_fixture.create_database_table(
            database=self.database, name="Customers"
        )
        self.invoices = data_fixture.create_database_table(
            database=self.database, name="Invoices"
        )
        self.name = data_fixture.create_text_field(
            table=self.customers, name="Name", primary=True
        )
        self.salary = data_fixture.create_text_field(
            table=self.customers, name="Salary"
        )
        self.age = data_fixture.create_number_field(table=self.customers, name="Age")
        self.number = data_fixture.create_text_field(
            table=self.invoices, name="Number", primary=True
        )
        self.status = data_fixture.create_single_select_field(
            table=self.invoices, name="Status"
        )
        self.paid = data_fixture.create_select_option(field=self.status, value="Paid")
        self.open = data_fixture.create_select_option(field=self.status, value="Open")
        self.customer = FieldHandler().create_field(
            self.admin,
            self.invoices,
            "link_row",
            name="Customer",
            link_row_table=self.customers,
        )
        self.endpoint = data_fixture.create_mcp_endpoint(
            user=self.admin, workspace=self.workspace
        )
        self.view = ViewHandler().create_view(
            self.admin, self.customers, "html_page", name="Shop", html=V1
        )

    def manifest(self, rights=("read", "add", "edit"), fields=None, invoices=False):
        entry = {
            "key": "customers",
            "table_id": self.customers.id,
            "rights": list(rights),
        }
        if fields is not None:
            entry["fields"] = [field.id for field in fields]
        tables = [entry]
        if invoices:
            tables.append(
                {
                    "key": "invoices",
                    "table_id": self.invoices.id,
                    "rights": ["read", "add", "edit"],
                }
            )
        return {"tables": tables, "screens": [{"key": "home", "title": "Home"}]}

    def member(self, permissions="MEMBER", grants=()):
        user, token = self.fixture.create_user_and_token()
        workspace_user = self.fixture.create_user_workspace(
            workspace=self.workspace, user=user, permissions=permissions
        )
        for table, level in grants:
            TableGrant.objects.create(
                workspace_user=workspace_user, table=table, level=level
            )
        return user, token

    def request(self, manifest=None, user=None):
        return PageAppHandler().request(
            user or self.admin, self.view, manifest or self.manifest(), via="mcp"
        )

    def call(self, method, path, body=None, token=None, view=None):
        view = view or self.view
        response = getattr(self.client, method)(
            f"/api/arabase/pages/{view.id}/app/{path}",
            # Escaped, as a browser sends it: a page may send half a character.
            None if body is None else json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"JWT {token or self.token}",
        )
        return response

    def state(self, token=None):
        return self.call("get", "", token=token).json()

    def approve(self, token=None):
        state = self.state(token)
        return self.call(
            "post",
            "approve/",
            {"request_digest": state["approval"]["request_digest"] or "none"},
            token=token,
        )

    def digest(self):
        return access_module.view_digest(HtmlPageView.objects.get(id=self.view.id))

    def rows(self, method, path="", body=None, token=None, key="customers", doc=None):
        path = f"tables/{key}/rows/{path}?document={doc or self.digest()}"
        return self.call(method, path, body, token=token)

    def create(self, values, request_id="request-0001", **kwargs):
        body = {"values": values, "request_id": request_id}
        return self.rows("post", body=body, **kwargs)

    def update(self, row, values, request_id="request-0002", **kwargs):
        body = {
            "values": values,
            "version": row["version"],
            "request_id": request_id,
        }
        return self.rows("patch", f"{row['id']}/", body, **kwargs)

    def list(self, body=None, **kwargs):
        return self.rows("post", "list/", body or {}, **kwargs)

    def protect(self, field):
        policy, _ = MCPProtectionPolicy.objects.get_or_create(endpoint=self.endpoint)
        MCPProtectedField.objects.create(policy=policy, field=field)


@pytest.fixture
def shop(data_fixture, api_client, monkeypatch):
    # The full text index is filled by a worker; this mode reads the cells.
    monkeypatch.setattr(SearchHandler, "can_use_full_text_search", lambda table: False)
    return Shop(data_fixture, api_client)


@pytest.fixture
def approved(shop):
    shop.request()
    assert shop.approve().status_code == 200
    return shop


@pytest.fixture
def limit(monkeypatch):
    """Take rights in a table from a person who may still change the page.

    No role of this fork is like that today; approvals must not rely on it.
    """

    limits = {}

    def limited(user, table):
        found = person_access(user, table)
        if user and (user.id, table.id) in limits:
            rights, hidden = limits[(user.id, table.id)]
            return PersonAccess(
                found.rights & rights, found.visible - hidden, found.writable - hidden
            )
        return found

    monkeypatch.setattr(access_module, "person_access", limited)
    monkeypatch.setattr(handler_module, "person_access", limited)
    return lambda user, table, rights, hidden=(): limits.update(
        {(user.id, table.id): (set(rights), {field.id for field in hidden})}
    )


# -- off by default, asking and approving --------------------------------------


def test_a_page_without_settings_stays_view_only(shop):
    state = shop.state()
    assert state["enabled"] is False
    assert state["approval"] is None
    assert state["runtime"]["can_save"] is False
    assert state["runtime"]["reason"] == "off"
    for response in (shop.list(), shop.create({"Name": "A"})):
        assert response.status_code == 403
        assert response.json() == {"code": "not_approved"}
    # And it is served as before.
    response = shop.client.get(
        reverse("api:database:views:item", kwargs={"view_id": shop.view.id}),
        HTTP_AUTHORIZATION=f"JWT {shop.token}",
    )
    assert response.json()["html"] == V1
    assert response.json()["page_app"] is None


def test_a_request_gives_nothing_until_a_person_approves(shop):
    shop.request()
    assert shop.state()["runtime"]["reason"] == "not_approved"
    assert shop.list().json()["code"] == "not_approved"
    approval = shop.state()["approval"]
    assert approval["status"] == "waiting"
    assert approval["can_approve"] is True
    table = approval["tables"][0]
    assert table["name"] == "Customers"
    assert [right["right"] for right in table["rights"]] == ["read", "add", "edit"]
    assert all(right["is_new"] for right in table["rights"])

    response = shop.approve()
    assert response.status_code == 200
    assert response.json()["approval"]["status"] == "approved"
    assert response.json()["approval"]["approved_by"] == "Noura"
    runtime = response.json()["runtime"]
    assert runtime["can_save"] is True
    assert runtime["reason"] is None
    assert runtime["screens"] == [{"key": "home", "title": "Home"}]
    assert runtime["tables"]["customers"]["can"] == {
        "read": True,
        "add": True,
        "edit": True,
    }
    names = [field["name"] for field in runtime["tables"]["customers"]["fields"]]
    assert names[0] == "Name"
    assert {"Salary", "Age"} <= set(names)


def test_removing_a_right_applies_at_once_and_adding_one_waits(approved):
    approved.request(approved.manifest(rights=["read"]))
    assert approved.state()["approval"]["status"] == "approved"
    assert approved.create({"Name": "A"}).json()["code"] == "not_allowed"
    assert approved.list().status_code == 200

    # Asking for it again does not bring it back.
    approved.request(approved.manifest(invoices=True))
    approval = approved.state()["approval"]
    assert approval["status"] == "asks_for_more"
    customers, invoices = approval["tables"]
    assert {r["right"]: r["is_new"] for r in customers["rights"]} == {
        "read": False,
        "add": True,
        "edit": True,
    }
    assert invoices["is_new"] is True
    assert approved.create({"Name": "A"}).status_code == 403
    assert approved.list(key="invoices").json()["code"] == "not_approved"
    assert approved.approve().status_code == 200
    assert approved.create({"Name": "A"}).status_code == 200


def test_a_field_added_later_waits_for_a_new_approval(approved):
    later = approved.fixture.create_text_field(table=approved.customers, name="Later")
    assert "Later" not in str(approved.state()["runtime"])
    response = approved.create({"Later": "x"})
    assert response.json()["fields"] == {"Later": ["unknown"]}
    fields = approved.state()["approval"]["tables"][0]["fields"]
    assert {"id": later.id, "name": "Later", "is_new": True} in fields


def test_an_approval_is_for_what_was_shown(shop):
    shop.request()
    seen = shop.state()
    body = {"request_digest": seen["approval"]["request_digest"]}

    shop.request(shop.manifest(invoices=True))
    response = shop.call("post", "approve/", body)
    assert response.status_code == 409
    assert response.json()["detail"] == "changed"

    # Back to the very same request: it is another one all the same.
    shop.request()
    assert shop.call("post", "approve/", body).status_code == 409

    body = {"request_digest": shop.state()["approval"]["request_digest"]}
    HtmlPageView.objects.filter(id=shop.view.id).update(html=EVIL)
    assert shop.call("post", "approve/", body).status_code == 409
    assert PageApp.objects.get().approved_manifest is None


def test_asking_for_nothing_in_between_does_not_reuse_a_request(shop):
    shop.request()
    first = shop.state()
    body = {"request_digest": first["approval"]["request_digest"]}
    shop.request({"tables": [], "screens": []})
    assert shop.state()["enabled"] is False
    assert shop.call("post", "approve/", body).status_code == 409

    shop.request(shop.manifest(invoices=True))
    response = shop.call("post", "approve/", body)
    assert response.status_code == 409
    assert response.json()["detail"] == "changed"
    assert PageApp.objects.get().approved_manifest is None
    assert PageApp.objects.get().requested_version == 3
    assert shop.state()["revision"] > first["revision"]


def test_asking_for_nothing_ends_the_approval_for_good(approved):
    approved.request({"tables": [], "screens": []})
    view = HtmlPageView.objects.get(id=approved.view.id)
    assert HtmlPageRevisionHandler().snapshot(view).app_manifest is None
    assert approved.list().json()["code"] == "not_approved"
    approved.request()
    assert approved.list().json()["code"] == "not_approved"
    assert approved.state()["approval"]["status"] == "waiting"


def test_a_field_made_while_the_screen_is_open_is_not_approved_unseen(shop):
    shop.request()
    body = {"request_digest": shop.state()["approval"]["request_digest"]}
    later = shop.fixture.create_text_field(table=shop.customers, name="Later")
    response = shop.call("post", "approve/", body)
    assert response.status_code == 409
    assert response.json()["detail"] == "changed"

    body = {"request_digest": shop.state()["approval"]["request_digest"]}
    # A name that changed is not what the person read either.
    FieldHandler().update_field(shop.admin, shop.salary, name="Notes")
    assert shop.call("post", "approve/", body).status_code == 409
    assert shop.approve().status_code == 200
    assert later.id in PageApp.objects.get().approved_manifest["tables"][0]["fields"]


def test_the_approver_must_hold_every_right(shop, limit):
    member, token = shop.member()
    shop.request()
    limit(member, shop.customers, {"read", "add"})
    assert shop.state(token)["approval"]["can_approve"] is False
    assert shop.state(token)["approval"]["request_digest"] is None
    response = shop.approve(token)
    assert response.status_code == 409
    assert response.json()["detail"] == "missing_rights"


def test_who_cannot_change_the_page_cannot_ask_approve_or_withdraw(approved):
    guest, token = approved.member(
        WORKSPACE_USER_PERMISSION_GUEST,
        [(approved.customers, TableAccessLevel.EDITOR)],
    )
    assert approved.state(token)["approval"] is None
    digest = approved.state()["approval"]["request_digest"]
    body = {"request_digest": digest}
    assert approved.call("post", "approve/", body, token=token).status_code >= 400
    assert approved.call("post", "withdraw/", token=token).status_code >= 400
    assert PageApp.objects.get().approved_by_id == approved.admin.id


def test_nobody_approves_in_somebody_elses_name(shop):
    shop.request()
    staff = shop.fixture.create_user(is_staff=True)
    token = generate_session_tokens_for_user(
        shop.admin, impersonated_by_user_id=staff.id
    )["access_token"]
    response = shop.approve(token)
    assert response.status_code == 403
    assert response.json()["detail"] == "impersonated"
    assert PageApp.objects.get().approved_manifest is None

    # Taking an approval back gives nobody anything.
    assert shop.approve().status_code == 200
    assert shop.call("post", "withdraw/", token=token).status_code == 200


def test_withdrawing_stops_the_page_at_once(approved):
    assert approved.list().status_code == 200
    assert approved.call("post", "withdraw/").status_code == 200
    assert approved.list().json()["code"] == "not_approved"
    assert approved.state()["approval"]["status"] == "waiting"


@pytest.mark.parametrize(
    "manifest",
    [
        [],
        {"token": 1},
        {"tables": [{"key": "a", "table_id": 1, "rights": ["delete"]}]},
        {"tables": [{"key": "a", "table_id": 1, "rights": []}]},
        {"tables": [{"key": "a", "table_id": 1, "rights": ["edit"]}]},
        {"tables": [{"key": "../a", "table_id": 1, "rights": ["read"]}]},
        {"tables": [{"key": "a", "table_id": True, "rights": ["read"]}]},
        {"tables": [{"key": "a", "table_id": 1, "rights": ["read"], "fields": []}]},
        {"tables": [{"key": "a", "table_id": 1, "rights": ["read"]}] * 2},
        {"screens": [{"key": "a", "title": "x" * 101}]},
        {"kit": "yes"},
    ],
)
def test_malformed_requests_are_refused(manifest):
    with pytest.raises(InvalidPageAppManifest):
        clean_manifest(manifest)


# -- rows ----------------------------------------------------------------------


def test_create_get_list_and_update(approved):
    row = approved.create({"Name": "Acme", f"field_{approved.age.id}": "5"}).json()
    assert row["raw"][f"field_{approved.name.id}"] == "Acme"
    assert row["raw"][f"field_{approved.age.id}"] == "5"
    assert approved.rows("get", f"{row['id']}/").json() == row

    changed = approved.update(row, {"Name": "Acme 2"})
    assert changed.status_code == 200
    assert changed.json()["version"] != row["version"]
    assert changed.json()["raw"][f"field_{approved.age.id}"] == "5"
    listed = approved.list().json()
    assert listed == {"rows": [changed.json()], "count": 1, "page": 1, "size": 50}

    # Through the normal action, so it can be undone like any other edit.
    assert approved.rows("get", "999999/").status_code == 404
    assert approved.rows("get", "999999/").json()["reason"] == "row_not_found"


def test_the_count_is_true_when_the_list_is_only_a_part(approved):
    model = approved.customers.get_model()
    model.objects.bulk_create(
        [model(**{f"field_{approved.name.id}": f"C{i}"}, order=i) for i in range(1, 8)]
    )
    result = approved.list({"page": 2, "size": 3}).json()
    assert result["count"] == 7
    assert [r["raw"][f"field_{approved.name.id}"] for r in result["rows"]] == [
        "C4",
        "C5",
        "C6",
    ]
    assert approved.list({"size": 5000}).json()["size"] == 200
    assert approved.list({"page": 0}).json()["code"] == "invalid"


def test_filters_sort_and_search(shop):
    shop.request(shop.manifest(invoices=True))
    shop.approve()
    acme = shop.create({"Name": "Acme", "Age": "5"}, "request-c001").json()
    shop.create({"Name": "Blue", "Age": "9"}, "request-c002")
    for number, status, customers in (
        ("1", "Paid", [acme["id"]]),
        ("2", shop.open.id, []),
    ):
        response = shop.create(
            {"Number": number, "Status": status, "Customer": customers},
            f"request-i00{number}",
            key="invoices",
        )
        assert response.status_code == 200, response.json()

    def names(filters=None, key="customers", **query):
        body = {"filters": filters or [], **query}
        response = shop.list(body, key=key)
        assert response.status_code == 200, response.json()
        field = shop.name if key == "customers" else shop.number
        return [row["raw"][f"field_{field.id}"] for row in response.json()["rows"]]

    def by(field, op, value=None):
        return [{"field": field, "op": op, "value": value}]

    assert names(by("Name", "equal", "Acme")) == ["Acme"]
    assert names(by("Name", "contains", "lu")) == ["Blue"]
    assert names(by("Age", "higher_than", 5)) == ["Blue"]
    assert names(by("Age", "lower_than", "9")) == ["Acme"]
    assert names(by("Salary", "empty")) == ["Acme", "Blue"]
    assert names(sort=[{"field": "Age", "dir": "desc"}]) == ["Blue", "Acme"]
    assert names(search="Acme") == ["Acme"]
    assert names(by("Status", "equal", "Paid"), "invoices") == ["1"]
    assert names(by("Status", "not_equal", shop.paid.id), "invoices") == ["2"]
    assert names(by("Customer", "link_row_has", acme["id"]), "invoices") == ["1"]
    # A value that cannot be used is refused: as "no filter" it would show all.
    for field, op, value, key in (
        ("Age", "higher_than", "many", "customers"),
        ("Age", "equal", "", "customers"),
        ("Name", "contains", None, "customers"),
        ("Name", "starts_with", "A", "customers"),
        ("Status", "equal", "Nope", "invoices"),
        ("Customer", "link_row_has", "Acme", "invoices"),
    ):
        response = shop.list({"filters": by(field, op, value)}, key=key)
        assert response.json() == {
            "code": "invalid",
            "fields": {field: ["invalid_filter"]},
        }


def test_dates_compare_by_day(shop):
    shop.fixture.create_date_field(table=shop.customers, name="Due")
    shop.request()
    shop.approve()
    for number, day in enumerate(("2026-01-01", "2026-01-02", "2026-01-03")):
        shop.create({"Name": day, "Due": day}, f"request-d00{number}")

    def days(op, value):
        response = shop.list({"filters": [{"field": "Due", "op": op, "value": value}]})
        if response.status_code != 200:
            return response.json()["code"]
        return [r["raw"][f"field_{shop.name.id}"] for r in response.json()["rows"]]

    assert days("equal", "2026-01-02") == ["2026-01-02"]
    assert days("higher_than", "2026-01-02") == ["2026-01-03"]
    assert days("lower_than", "2026-01-02") == ["2026-01-01"]
    assert days("equal", "2026-02-31") == "invalid"
    assert days("equal", "UTC?2026-01-02?exact_date") == "invalid"


def test_bad_values_name_the_field_and_save_nothing(approved):
    response = approved.create({"Name": "A", "Age": "many"})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid"
    assert list(response.json()["fields"]) == ["Age"]
    assert approved.customers.get_model().objects.count() == 0
    # The id was not used up by a save that did not happen.
    assert approved.create({"Name": "A", "Age": "1"}).status_code == 200


@pytest.mark.parametrize("text", ["a\x00b", "\x00", "a\ud800b"])
def test_text_the_database_cannot_hold_is_refused(approved, text):
    for op in ("equal", "not_equal", "contains"):
        response = approved.list(
            {"filters": [{"field": "Name", "op": op, "value": text}]}
        )
        assert response.status_code == 400
        assert response.json() == {
            "code": "invalid",
            "fields": {"Name": ["invalid_filter"]},
        }
    response = approved.list(
        {"filters": [{"field": "Age", "op": "equal", "value": text}]}
    )
    assert response.json()["fields"] == {"Age": ["invalid_filter"]}
    assert approved.list({"search": text}).status_code == 400
    for query in (
        {"filters": [{"field": text, "op": "empty"}]},
        {"sort": [{"field": text}]},
    ):
        assert approved.list(query).status_code == 400

    refused = {"code": "invalid", "fields": {"Name": ["invalid_value"]}}
    for value in (text, [text], {"id": text}, {text: 1}):
        assert approved.create({"Name": value}).json() == refused
    assert approved.create({text: "x"}).status_code == 400
    row = approved.create({"Name": "A"}).json()
    assert approved.update(row, {"Name": text}).json() == refused
    assert approved.list().json()["count"] == 1
    with pytest.raises(InvalidPageAppManifest):
        clean_manifest({"screens": [{"key": "home", "title": text}]})


def test_a_link_takes_ids_only(shop):
    # A name would let a page test which names exist in a table it does not have.
    shop.request(shop.manifest(invoices=True))
    shop.approve()
    acme = shop.create({"Name": "Acme"}).json()
    for value in (["Acme"], [999999], "1", [True]):
        response = shop.create(
            {"Number": "1", "Customer": value}, "request-l001", key="invoices"
        )
        assert response.json()["fields"] == {"Customer": ["invalid_value"]}
    response = shop.create(
        {"Number": "1", "Customer": [acme["id"]]}, "request-l001", key="invoices"
    )
    assert response.json()["raw"][f"field_{shop.customer.id}"][0]["value"] == "Acme"


def test_two_people_on_one_row(approved):
    row = approved.create({"Name": "Acme"}).json()
    RowHandler().update_row_by_id(
        approved.admin,
        approved.customers,
        row["id"],
        {f"field_{approved.name.id}": "Changed elsewhere"},
    )
    response = approved.update(row, {"Name": "Mine"})
    assert response.status_code == 409
    current = response.json()["current"]
    assert response.json()["code"] == "conflict"
    assert current["raw"][f"field_{approved.name.id}"] == "Changed elsewhere"
    assert approved.rows("get", f"{row['id']}/").json() == current
    # Having seen it, the person may save over it.
    assert approved.update(current, {"Name": "Mine"}).status_code == 200


def test_renaming_a_linked_row_is_not_a_conflict(shop):
    shop.request(shop.manifest(invoices=True))
    shop.approve()
    acme = shop.create({"Name": "Acme"}).json()
    invoice = shop.create(
        {"Number": "1", "Customer": [acme["id"]]}, "request-r001", key="invoices"
    ).json()
    shop.update(acme, {"Name": "Acme Ltd"})
    response = shop.update(invoice, {"Number": "2"}, "request-r002", key="invoices")
    assert response.status_code == 200


def test_repeating_a_save_saves_once(approved):
    first = approved.create({"Name": "Acme"}).json()
    assert approved.create({"Name": "Acme"}).json() == first
    assert approved.customers.get_model().objects.count() == 1

    # The update went through but its answer was lost: the old version is sent again.
    changed = approved.update(first, {"Name": "Acme 2"}).json()
    assert approved.update(first, {"Name": "Acme 2"}).json() == changed

    # The same id for something else is not a repeat.
    response = approved.create({"Name": "Other"})
    assert response.json() == {"code": "invalid", "reason": "request_reused"}
    assert approved.create({"Name": "X"}, request_id="short").status_code == 400


def test_adding_without_reading_gives_back_only_what_was_sent(shop):
    row = RowHandler().create_row(
        shop.admin, shop.customers, {f"field_{shop.name.id}": "Acme"}
    )
    manifest = shop.manifest(invoices=True)
    manifest["tables"] = [{**manifest["tables"][1], "rights": ["add"]}]
    shop.request(manifest)
    assert shop.approve().status_code == 200

    values = {"Number": "INV-1", "Customer": [row.id], "Status": "Paid"}
    first = shop.create(values, key="invoices").json()
    sent = {
        f"field_{shop.number.id}": "INV-1",
        f"field_{shop.customer.id}": [row.id],
        f"field_{shop.status.id}": "Paid",
    }
    assert first == {"id": first["id"], "raw": sent}

    # Nor what became of it since, not even that it is gone.
    created = RowHandler().get_row(shop.admin, shop.invoices, first["id"])
    RowHandler().update_row(
        shop.admin, shop.invoices, created, {f"field_{shop.number.id}": "s3cret"}
    )
    assert shop.create(values, key="invoices").json() == first
    RowHandler().delete_row(shop.admin, shop.invoices, created)
    assert shop.create(values, key="invoices").json() == first


def test_a_request_id_belongs_to_one_person(approved):
    first = approved.create({"Name": "Acme"}).json()
    _member, token = approved.member()
    second = approved.create({"Name": "Acme"}, token=token).json()
    assert second["id"] != first["id"]
    assert PageAppWrite.objects.count() == 2


def test_a_page_that_saves_too_often_is_told_to_wait(approved):
    with patch("arabase.api.page_app.views.WRITE_RATE", "2/m"):
        codes = [
            approved.create({"Name": "A"}, f"request-t00{i}").status_code
            for i in range(3)
        ]
    assert codes == [200, 200, 429]
    assert approved.list().status_code == 200


# -- staying inside the approval -------------------------------------------------


def test_html_changed_by_someone_with_less_stops_the_page_for_an_admin(approved, limit):
    member, member_token = approved.member()
    limit(member, approved.customers, {"read"})
    response = approved.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
        {"html": EVIL},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {member_token}",
    )
    assert response.status_code == 200

    # An administrator opens it: their wider access is not available to it.
    assert approved.state()["runtime"]["reason"] == "changed"
    for call in (
        approved.list(),
        approved.create({"Name": "x"}),
        approved.rows("get", "1/"),
    ):
        assert call.json() == {"code": "not_approved", "reason": "changed"}
    assert approved.state()["approval"]["status"] == "document_changed"
    # Editing on top of it does not launder it either.
    approved.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
        {"html": EVIL + "<!-- -->"},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {approved.token}",
    )
    assert approved.list().json()["reason"] == "changed"


def test_html_changed_by_someone_with_every_right_keeps_working(approved):
    _member, token = approved.member()
    approved.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
        {"html": V2},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {token}",
    )
    assert HtmlPageView.objects.get().html == V2
    assert approved.list().status_code == 200


def test_a_field_in_the_trash_is_not_carried_to_new_code(approved, limit):
    member, token = approved.member()
    limit(member, approved.customers, {"read", "add", "edit"}, hidden=[approved.salary])
    FieldHandler().delete_field(approved.admin, approved.salary)
    response = approved.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
        {"html": EVIL},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {token}",
    )
    assert response.status_code == 200
    TrashHandler.restore_item(approved.admin, "field", approved.salary.id)

    # The rest was theirs to carry. The restored field is a new one to approve.
    assert approved.list().status_code == 200
    assert f"field_{approved.salary.id}" not in str(approved.list().json())
    assert "Salary" not in str(approved.state()["runtime"])
    assert approved.create({"Salary": "x"}).json()["fields"] == {"Salary": ["unknown"]}
    fields = approved.state()["approval"]["tables"][0]["fields"]
    assert {"id": approved.salary.id, "name": "Salary", "is_new": True} in fields


def test_nothing_is_carried_when_every_approved_field_is_in_the_trash(shop):
    shop.request(shop.manifest(fields=[shop.salary]))
    assert shop.approve().status_code == 200
    FieldHandler().delete_field(shop.admin, shop.salary)
    shop.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": shop.view.id}),
        {"html": V2},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {shop.token}",
    )
    TrashHandler.restore_item(shop.admin, "field", shop.salary.id)
    assert shop.list().json() == {"code": "not_approved", "reason": "changed"}


def test_allowing_outside_scripts_counts_as_a_change(approved, limit):
    member, _token = approved.member()
    limit(member, approved.customers, set())
    mcp.update_page_view(
        member,
        approved.workspace,
        approved.view.id,
        allow_external_resources=True,
        endpoint=approved.fixture.create_mcp_endpoint(
            user=member, workspace=approved.workspace
        ),
    )
    assert approved.list().json()["reason"] == "changed"


def test_switching_external_resources_on_always_needs_a_new_approval(approved):
    def switch(**values):
        response = approved.client.patch(
            reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
            values,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {approved.token}",
        )
        assert response.status_code == 200

    assert approved.state()["approval"]["external_resources"] is False
    switch(allow_external_resources=True, html=V2)
    assert approved.list().json()["reason"] == "changed"
    approval = approved.state()["approval"]
    assert approval["status"] == "document_changed"
    assert approval["external_resources"] is True

    assert approved.approve().status_code == 200
    # Already accepted, and switching them off only takes something away.
    switch(allow_external_resources=True, html=V1)
    assert approved.list().status_code == 200
    switch(allow_external_resources=False)
    assert approved.list().status_code == 200


def test_a_window_left_open_on_the_old_document_gets_nothing(shop):
    HtmlPageView.objects.filter(id=shop.view.id).update(html=EVIL)
    evil = shop.digest()
    HtmlPageView.objects.filter(id=shop.view.id).update(html=V2)
    shop.request()
    shop.approve()
    assert shop.list().status_code == 200
    response = shop.list(doc=evil)
    assert response.json() == {"code": "not_approved", "reason": "stale"}
    assert shop.create({"Name": "x"}, doc=evil).status_code == 403


def test_undoing_an_edit_does_not_bring_an_approval_along(approved):
    session = "page-app-session"
    approved.client.patch(
        reverse("api:database:views:item", kwargs={"view_id": approved.view.id}),
        {"html": V2},
        format="json",
        HTTP_AUTHORIZATION=f"JWT {approved.token}",
        HTTP_CLIENTSESSIONID=session,
    )
    assert approved.list().status_code == 200
    ActionHandler.undo(
        approved.admin, [UpdateViewActionType.scope(approved.view.id)], session
    )
    assert HtmlPageView.objects.get().html == V1
    assert approved.list().json()["reason"] == "changed"


def test_a_restore_asks_again_and_brings_no_right_back(approved):
    args = (approved.admin, approved.workspace, approved.view.id)
    mcp.update_page_view(
        *args,
        html=V2,
        app=approved.manifest(rights=["read"]),
        endpoint=approved.endpoint,
    )
    assert approved.create({"Name": "x"}).json()["code"] == "not_allowed"
    revision = mcp.list_page_revisions(*args)[0]

    result = mcp.restore_page_revision(
        *args, revision["revision_id"], endpoint=approved.endpoint
    )
    assert HtmlPageView.objects.get().html == V1
    assert result["app"]["needs_approval"] is True
    assert result["app"]["requested"]["tables"][0]["rights"] == ["read", "add", "edit"]
    assert result["app"]["approved"]["tables"][0]["rights"] == ["read"]
    assert approved.create({"Name": "x"}).status_code == 403
    assert approved.list().json()["reason"] == "changed"


def test_mcp_can_only_ask(shop):
    result = mcp.create_page_view(
        shop.admin,
        shop.workspace,
        shop.customers.id,
        "App",
        html=V1,
        endpoint=shop.endpoint,
        app=shop.manifest(),
    )
    assert result["app"]["needs_approval"] is True
    assert result["app"]["approved"] is None
    assert result["url"].endswith(f"/page/{result['view_id']}")
    assert result["url"].startswith("http")
    shop.view = HtmlPageView.objects.get(id=result["view_id"])
    assert shop.list().json()["code"] == "not_approved"

    args = (shop.admin, shop.workspace)
    listed = mcp.list_page_views(*args, shop.customers.id)
    read = mcp.get_page_view(*args, result["view_id"], endpoint=shop.endpoint)
    assert result["url"] in [item["url"] for item in listed]
    assert read["url"] == result["url"]

    shop.approve()
    result = mcp.update_page_view(
        *args,
        shop.view.id,
        app=shop.manifest(invoices=True),
        endpoint=shop.endpoint,
    )
    assert result["app"]["needs_approval"] is True
    assert shop.list(key="invoices").json()["code"] == "not_approved"
    assert shop.list().status_code == 200

    # A mistake is explained in the result and changes nothing.
    version = PageApp.objects.get().requested_version
    result = mcp.update_page_view(
        *args,
        shop.view.id,
        app={"tables": [{"key": "a", "table_id": 1, "rights": ["delete"]}]},
        endpoint=shop.endpoint,
    )
    assert "read, add, edit" in result["app_error"]
    assert PageApp.objects.get().requested_version == version


def test_sanad_can_only_ask(shop):
    endpoint = sanad.SanadEndpoint(user=shop.admin, workspace=shop.workspace)
    result = sanad.request_page_app(
        endpoint,
        sanad.RequestPageAppInput(view_id=shop.view.id, app=shop.manifest()),
    )
    assert result["app"]["needs_approval"] is True
    assert shop.list().json()["code"] == "not_approved"
    assert not any("approve" in tool.name for tool in sanad.get_tools())
    with pytest.raises(ValueError):
        sanad.request_page_app(
            endpoint,
            sanad.RequestPageAppInput(view_id=shop.view.id, app={"tables": [{}]}),
        )

    # Its restore carries nothing over either.
    shop.approve()
    sanad.write_page_view(
        endpoint, sanad.WritePageViewInput(view_id=shop.view.id, html=V2)
    )
    assert shop.list().status_code == 200
    revision = mcp.list_page_revisions(shop.admin, shop.workspace, shop.view.id)[0]
    sanad.restore_page_view_revision(
        endpoint,
        sanad.RestorePageViewRevisionInput(
            view_id=shop.view.id, revision_id=revision["revision_id"]
        ),
    )
    assert shop.list().json()["reason"] == "changed"


def test_the_approver_losing_access_stops_what_they_allowed(shop, limit):
    member, token = shop.member()
    shop.request()
    assert shop.approve(token).status_code == 200
    assert shop.create({"Name": "A"}).status_code == 200

    limit(member, shop.customers, {"read"})
    assert shop.create({"Name": "B"}, "request-b001").json()["code"] == "not_approved"
    assert shop.list().status_code == 200
    limit(member, shop.customers, set())
    assert shop.list().json()["code"] == "not_approved"


@pytest.mark.parametrize("how", ["left", "deactivated", "deleted"])
def test_the_approver_leaving_stops_the_page(shop, how):
    member, token = shop.member()
    shop.request()
    shop.approve(token)
    assert shop.list().status_code == 200
    if how == "left":
        shop.workspace.workspaceuser_set.filter(user=member).delete()
    elif how == "deactivated":
        member.is_active = False
        member.save()
    else:
        member.delete()
    assert shop.list().json()["code"] == "not_approved"
    assert shop.state()["runtime"]["reason"] == "not_approved"
    assert shop.state()["approval"]["status"] == "approver_gone"
    assert shop.approve().status_code == 200
    assert shop.list().status_code == 200


# -- the person using it ---------------------------------------------------------


def test_the_page_never_gives_a_guest_more_than_they_have(shop):
    shop.request(shop.manifest(invoices=True))
    shop.approve()
    row = shop.create({"Name": "Acme"}).json()
    _guest, viewer = shop.member(
        WORKSPACE_USER_PERMISSION_GUEST, [(shop.customers, TableAccessLevel.VIEWER)]
    )
    runtime = shop.state(viewer)["runtime"]
    assert list(runtime["tables"]) == ["customers"]
    assert "Invoices" not in str(runtime)
    assert runtime["can_save"] is False
    assert runtime["reason"] == "not_allowed"
    assert shop.list(token=viewer).json()["count"] == 1
    assert shop.create({"Name": "x"}, token=viewer).json()["code"] == "not_allowed"
    assert shop.update(row, {"Name": "x"}, token=viewer).status_code == 403
    assert shop.list(token=viewer, key="invoices").json()["code"] == "not_allowed"

    _guest, editor = shop.member(
        WORKSPACE_USER_PERMISSION_GUEST, [(shop.customers, TableAccessLevel.EDITOR)]
    )
    assert shop.create({"Name": "y"}, token=editor).status_code == 200


def test_somebody_outside_the_workspace_gets_nothing(approved, data_fixture):
    _stranger, token = data_fixture.create_user_and_token()
    for response in (
        approved.call("get", "", token=token),
        approved.list(token=token),
        approved.create({"Name": "x"}, token=token),
    ):
        assert response.status_code in (400, 401, 404)
        assert "Customers" not in str(response.json())


def test_a_visitor_cannot_use_the_app(approved):
    view = ViewHandler().update_view(approved.admin, approved.view, public=True)
    view = view.updated_view_instance
    for identifier in (view.id, view.slug):
        for path in ("", "tables/customers/rows/", "tables/customers/rows/list/"):
            for method in ("get", "post"):
                response = getattr(approved.client, method)(
                    f"/api/arabase/pages/{identifier}/app/{path}", {}, format="json"
                )
                assert response.status_code in (401, 404, 405)
    info = approved.client.get(
        reverse("api:database:views:public_info", kwargs={"slug": view.slug})
    )
    assert info.status_code == 200
    page_app = info.json()["view"]["page_app"]
    assert set(page_app) == {"enabled", "kit", "look", "revision", "content_digest"}
    assert "rights" not in str(info.json())


# -- other tables and hidden fields ------------------------------------------------


def test_a_table_of_another_workspace_does_not_exist(shop, data_fixture):
    other = data_fixture.create_database_table(user=shop.admin, name="Elsewhere")
    data_fixture.create_text_field(table=other, name="Name", primary=True)
    manifest = {"tables": [{"key": "x", "table_id": other.id, "rights": ["read"]}]}
    # The same person may read it, but not through this workspace's page.
    with pytest.raises(InvalidPageAppManifest) as error:
        shop.request(manifest)
    with pytest.raises(InvalidPageAppManifest) as missing:
        shop.request(
            {"tables": [{"key": "x", "table_id": 999999999, "rights": ["read"]}]}
        )
    assert str(error.value).replace(str(other.id), "N") == str(missing.value).replace(
        "999999999", "N"
    )

    # Nor when it got into the stored rows some other way.
    shop.request()
    shop.approve()
    page_app = PageApp.objects.get()
    entry = {**page_app.approved_manifest["tables"][0], "table_id": other.id}
    page_app.requested_manifest["tables"] = [entry]
    page_app.approved_manifest["tables"] = [entry]
    page_app.save()
    assert shop.list().json()["code"] in ("not_allowed", "not_approved")
    assert "Elsewhere" not in str(shop.state())
    with pytest.raises(PageAppApprovalRefused):
        PageAppHandler().approve(shop.admin, shop.view, "none")


def test_a_field_of_another_table_cannot_be_asked_for(shop):
    with pytest.raises(InvalidPageAppManifest):
        shop.request(shop.manifest(fields=[shop.name, shop.number]))


def _nothing_about(shop, field, value, token=None):
    """Every way to ask about a field answers as if it did not exist."""

    name, key = field.name, f"field_{field.id}"
    runtime = shop.state(token)["runtime"]
    assert name not in [f["name"] for f in runtime["tables"]["customers"]["fields"]]
    listed = shop.list(token=token)
    assert listed.status_code == 200, listed.json()
    assert value not in str(listed.json())
    assert key not in str(listed.json())
    unknown = shop.list({"filters": [{"field": "Nope", "op": "empty"}]}, token=token)
    for wanted in (name, key):
        for body in (
            {"filters": [{"field": wanted, "op": "equal", "value": value}]},
            {"sort": [{"field": wanted, "dir": "asc"}]},
        ):
            response = shop.list(body, token=token)
            assert response.status_code == unknown.status_code
            assert response.json() == {
                "code": "invalid",
                "fields": {wanted: ["unknown"]},
            }
        response = shop.create({wanted: "x"}, "request-h001", token=token)
        assert response.json() == {"code": "invalid", "fields": {wanted: ["unknown"]}}
    assert shop.list({"search": "Acme"}, token=token).json()["count"] == 1
    assert shop.list({"search": value}, token=token).json()["count"] == 0


def test_a_field_left_out_of_the_manifest_does_not_exist(shop):
    shop.request(shop.manifest(fields=[shop.name, shop.age]))
    shop.approve()
    RowHandler().create_row(
        shop.admin,
        shop.customers,
        {f"field_{shop.name.id}": "Acme", f"field_{shop.salary.id}": "s3cret"},
    )
    _nothing_about(shop, shop.salary, "s3cret")


def test_a_protected_field_does_not_exist(shop):
    shop.protect(shop.salary)
    shop.request()
    assert shop.state()["approval"]["tables"][0]["protected_fields"] >= 1
    assert shop.approve().status_code == 200
    RowHandler().create_row(
        shop.admin,
        shop.customers,
        {f"field_{shop.name.id}": "Acme", f"field_{shop.salary.id}": "s3cret"},
    )
    _nothing_about(shop, shop.salary, "s3cret")


def test_protecting_a_field_later_takes_it_away_with_what_is_made_of_it(approved):
    formula = FieldHandler().create_field(
        approved.admin,
        approved.customers,
        "formula",
        name="Copy",
        formula="field('Salary')",
    )
    approved.request()
    approved.approve()
    row = approved.create({"Name": "Acme", "Salary": "s3cret"}).json()
    assert row["raw"][f"field_{formula.id}"] == "s3cret"

    approved.protect(approved.salary)
    _nothing_about(approved, approved.salary, "s3cret")
    _nothing_about(approved, formula, "s3cret")
    # An error or a conflict does not bring it out either.
    response = approved.update({**row, "version": "00"}, {"Name": "x"})
    assert response.status_code == 409
    assert "s3cret" not in str(response.json())


def test_a_viewer_does_not_stop_a_page_with_their_own_assistant(approved):
    """They may keep a field from their assistant, but change a page for nobody."""

    viewer, _ = approved.member("VIEWER")
    theirs = approved.fixture.create_mcp_endpoint(
        user=viewer, workspace=approved.workspace
    )
    policy, _ = MCPProtectionPolicy.objects.get_or_create(endpoint=theirs)
    MCPProtectedField.objects.create(policy=policy, field=approved.salary)

    assert approved.create({"Name": "Acme", "Salary": "s3cret"}).status_code == 200
    assert f"field_{approved.salary.id}" in str(approved.list().json())

    # Whoever protects the field as well still does, with the viewer's policy beside it.
    approved.protect(approved.salary)
    _nothing_about(approved, approved.salary, "s3cret")
    MCPProtectedField.objects.filter(policy__endpoint=approved.endpoint).delete()

    # And so does the policy of the viewer when they are no viewer any more.
    assert f"field_{approved.salary.id}" in str(approved.list().json())
    WorkspaceUser.objects.filter(user=viewer).update(permissions="MEMBER")
    _nothing_about(approved, approved.salary, "s3cret")


def test_when_protection_cannot_be_worked_out_the_table_is_closed(approved):
    approved.protect(approved.salary)
    with patch.object(
        access_module, "protected_output_fields", side_effect=RuntimeError()
    ):
        assert approved.list().status_code == 403
        assert approved.create({"Name": "x"}).status_code == 403


def test_a_link_a_guest_cannot_follow_does_not_exist_for_them(shop):
    shop.view = ViewHandler().create_view(
        shop.admin, shop.invoices, "html_page", name="Invoices", html=V1
    )
    shop.request(shop.manifest(invoices=True))
    shop.approve()
    acme = shop.create({"Name": "Acme"}).json()
    shop.create(
        {"Number": "1", "Customer": [acme["id"]]}, "request-g001", key="invoices"
    )
    _guest, token = shop.member(
        WORKSPACE_USER_PERMISSION_GUEST, [(shop.invoices, TableAccessLevel.EDITOR)]
    )
    listed = shop.list(token=token, key="invoices").json()
    assert listed["count"] == 1
    assert "Acme" not in str(listed)
    response = shop.list(
        {"filters": [{"field": "Customer", "op": "link_row_has", "value": 1}]},
        token=token,
        key="invoices",
    )
    assert response.json()["fields"] == {"Customer": ["unknown"]}


def test_a_file_comes_without_its_address(shop, data_fixture):
    field = data_fixture.create_file_field(table=shop.customers, name="Photo")
    data_fixture.create_password_field(table=shop.customers, name="Password")
    shop.request()
    shop.approve()
    file = data_fixture.create_user_file(original_name="a.png")
    RowHandler().create_row(
        shop.admin,
        shop.customers,
        {f"field_{field.id}": [{"name": file.name, "visible_name": "a.png"}]},
    )
    [value] = shop.list().json()["rows"][0]["raw"][f"field_{field.id}"]
    assert value["visible_name"] == "a.png"
    assert not {"url", "name", "thumbnails"} & set(value)
    assert file.name not in str(shop.list().json())
    fields = {
        f["name"]: f for f in shop.state()["runtime"]["tables"]["customers"]["fields"]
    }
    assert fields["Photo"]["readOnly"] is True
    assert "Password" not in fields
    response = shop.create({"Photo": []})
    assert response.json()["fields"] == {"Photo": ["read_only"]}


# -- copies and old data ------------------------------------------------------------


def test_a_page_keeps_the_look_it_was_made_with(shop):
    """A new default colour never repaints an app people already use."""

    handler = PageAppHandler()
    manifest = {**shop.manifest(), "kit": True}
    page_app = handler.request(shop.admin, shop.view, manifest, "mcp")
    assert page_app.look == "mono"

    PageApp.objects.update(look="sage")
    assert handler.request(shop.admin, shop.view, manifest, "mcp").look == "sage"
    copy = ViewHandler().duplicate_view(shop.admin, shop.view)
    assert PageApp.objects.get(view_id=copy.id).look == "sage"


def test_an_export_from_before_there_were_looks_stays_sage(shop):
    manifest = {**shop.manifest(), "kit": True}
    PageAppHandler().request(shop.admin, shop.view, manifest, "mcp")
    export = HtmlPageViewType.export_serialized

    def old_export(*args, **kwargs):
        serialized = export(*args, **kwargs)
        assert serialized.pop("page_app_look") == "mono"
        return serialized

    with patch.object(HtmlPageViewType, "export_serialized", old_export):
        copy = ViewHandler().duplicate_view(shop.admin, shop.view)
    assert PageApp.objects.get(view_id=copy.id).look == "sage"


def test_a_copy_asks_but_is_not_approved(approved):
    copy = ViewHandler().duplicate_view(approved.admin, approved.view)
    page_app = PageApp.objects.get(view_id=copy.id)
    assert (
        page_app.requested_manifest
        == PageApp.objects.get(view=approved.view).requested_manifest
    )
    assert page_app.approved_manifest is None
    approved.view = copy
    assert approved.list().json()["code"] == "not_approved"


def test_a_copied_database_asks_for_its_own_tables(shop, data_fixture):
    from jadawel.core.handler import CoreHandler

    shop.request(
        {
            "tables": [
                shop.manifest(fields=[shop.name])["tables"][0],
                shop.manifest(invoices=True)["tables"][1],
            ]
        }
    )
    shop.approve()
    copy = CoreHandler().duplicate_application(shop.admin, shop.database)
    page_app = PageApp.objects.get(view__table__database_id=copy.id)
    ids = {t["key"]: t["table_id"] for t in page_app.requested_manifest["tables"]}
    tables = {t.name: t.id for t in copy.table_set.all()}
    assert ids == {"customers": tables["Customers"], "invoices": tables["Invoices"]}
    [field_id] = page_app.requested_manifest["tables"][0]["fields"]
    assert field_id != shop.name.id
    assert copy.table_set.get(name="Customers").field_set.filter(id=field_id).exists()
    assert page_app.approved_manifest is None


def test_an_old_revision_without_a_request_still_restores(shop):
    revision = shop.view.revisions.create(html=V2)
    result = mcp.restore_page_revision(
        shop.admin, shop.workspace, shop.view.id, revision.id, endpoint=shop.endpoint
    )
    assert "app" not in result
    assert HtmlPageView.objects.get().html == V2


def test_listing_does_not_ask_the_database_per_row(approved):
    model = approved.customers.get_model()

    def queries():
        with CaptureQueriesContext(connection) as captured:
            assert approved.list().status_code == 200
        return len(captured)

    model.objects.create(**{f"field_{approved.name.id}": "A"})
    queries()
    few = queries()
    model.objects.bulk_create([model(order=i) for i in range(2, 40)])
    assert queries() <= few + 1


# -- open windows --------------------------------------------------------------


def test_an_edit_over_mcp_reaches_open_windows(approved, view_updates):
    args = (approved.admin, approved.workspace, approved.view.id)
    with view_updates() as sent:
        mcp.update_page_view(*args, html=V2, endpoint=approved.endpoint)

    group, payload, ignored_window = sent[-1]
    # Only who listens to the table, as with every other change of a view.
    assert {item[0] for item in sent} == {f"table-{approved.customers.id}"}
    assert ignored_window is None
    assert payload["view_id"] == approved.view.id
    assert payload["view"]["html"] == V2
    page_app = payload["view"]["page_app"]
    assert page_app["content_digest"] == approved.digest()
    assert page_app["revision"] == PageApp.objects.get().revision
    # What it asks for and who approved it stays behind the page's own address.
    assert set(page_app) == {"enabled", "kit", "look", "revision", "content_digest"}
    assert "filters" not in payload["view"]


def test_open_windows_get_the_page_with_its_new_request(approved, view_updates):
    args = (approved.admin, approved.workspace, approved.view.id)
    more = approved.manifest(invoices=True)
    with view_updates() as sent:
        mcp.update_page_view(*args, html=V2, app=more, endpoint=approved.endpoint)
    revision = PageApp.objects.get().revision
    assert sent[-1][1]["view"]["html"] == V2
    assert sent[-1][1]["view"]["page_app"]["revision"] == revision

    # Also when nothing else changes.
    for ask in (
        lambda: mcp.update_page_view(*args, app=more, endpoint=approved.endpoint),
        lambda: PageAppHandler().request(
            approved.admin, approved.view, more, via="sanad"
        ),
    ):
        with view_updates() as sent:
            ask()
        assert PageApp.objects.get().revision > revision
        revision = PageApp.objects.get().revision
        assert sent[-1][1]["view"]["page_app"]["revision"] == revision


def test_a_restore_over_mcp_reaches_open_windows(approved, view_updates):
    args = (approved.admin, approved.workspace, approved.view.id)
    mcp.update_page_view(*args, html=V2, endpoint=approved.endpoint)
    revision = mcp.list_page_revisions(*args)[0]["revision_id"]
    with view_updates() as sent:
        mcp.restore_page_revision(*args, revision, endpoint=approved.endpoint)
    assert sent[-1][1]["view"]["html"] == V1
    assert sent[-1][1]["view"]["page_app"]["content_digest"] == approved.digest()


def test_an_edit_that_is_rolled_back_reaches_nobody(approved, view_updates):
    args = (approved.admin, approved.workspace, approved.view.id)
    with view_updates() as sent:
        with pytest.raises(RuntimeError), transaction.atomic():
            mcp.update_page_view(*args, html=V2, endpoint=approved.endpoint)
            raise RuntimeError
    assert sent == []
    assert HtmlPageView.objects.get().html == V1


def test_an_edit_over_mcp_is_not_sent_to_the_public_link(approved, view_updates):
    ViewHandler().update_view(approved.admin, approved.view, public=True)
    args = (approved.admin, approved.workspace, approved.view.id)
    with view_updates() as sent:
        mcp.update_page_view(*args, html=V2, endpoint=approved.endpoint)
    assert sent
    assert {item[0] for item in sent} == {f"table-{approved.customers.id}"}
