"""Dashboard filters: a viewer picks a value and the linked widgets show only matching
data (docs/DASHBOARD_FILTERS.md).

The server decides everything: the fields come from the links an editor saved, never
from the request, and a link that no longer holds does nothing.
"""

import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

from django.conf import settings
from django.db import transaction
from django.shortcuts import reverse

import pytest
import responses
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
)

from arabase.dashboard.filters import links
from arabase.dashboard.share.handler import DashboardShareHandler
from arabase.dashboard.widgets.models import FilterWidget
from arabase.integrations.local_jadawel.upcoming_rows import (
    LocalJadawelUpcomingRowsUserServiceType,
)
from arabase.saved_dashboards.models import SavedDashboard
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.models import TableAccessLevel, TableGrant
from jadawel.contrib.dashboard.data_sources.service import DashboardDataSourceService
from jadawel.contrib.dashboard.widgets.service import WidgetService
from jadawel.contrib.dashboard.widgets.trash_types import WidgetTrashableItemType
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.trash.trash_types import FieldTrashableItemType
from jadawel.core.action.handler import ActionHandler
from jadawel.core.action.registries import action_type_registry
from jadawel.core.action.scopes import ApplicationActionScopeType
from jadawel.core.handler import CoreHandler
from jadawel.core.registries import ImportExportConfig
from jadawel.core.services.registries import service_type_registry
from jadawel.core.trash.handler import TrashHandler


class Board:
    """A dashboard over an orders table, with shortcuts to change and read it."""

    def __init__(self, data_fixture, api_client):
        self.data_fixture = data_fixture
        self.api_client = api_client
        self.user, self.token = data_fixture.create_user_and_token(
            session_id="session-id"
        )
        self.workspace = data_fixture.create_workspace(user=self.user)
        self.database = data_fixture.create_database_application(
            workspace=self.workspace
        )
        self.table = data_fixture.create_database_table(database=self.database)
        create = self.create_field
        self.name = create("text", "Name", primary=True)
        self.status = create(
            "single_select",
            "Status",
            select_options=[
                {"value": "Open", "color": "blue"},
                {"value": "Closed", "color": "red"},
            ],
        )
        self.tags = create(
            "multiple_select",
            "Tags",
            select_options=[
                {"value": "New", "color": "blue"},
                {"value": "Hot", "color": "red"},
            ],
        )
        self.paid = create("boolean", "Paid")
        self.amount = create("number", "Amount", number_decimal_places=2)
        self.rating = create("rating", "Rating")
        self.day = create("date", "Day")
        self.moment = create("date", "Moment", date_include_time=True)
        self.salary = create("number", "Salary")

        status = {o.value: o.id for o in self.status.select_options.all()}
        tag = {o.value: o.id for o in self.tags.select_options.all()}
        self.rows = [
            ("Alpha", "Open", ["New", "Hot"], True, "10.50", 1, "2026-01-10", 100),
            ("Beta", "Closed", ["Hot"], False, "20.00", 2, "2026-01-20", 200),
            ("Gamma 50%", "Open", [], False, "30.00", 3, "2026-02-01", 300),
            ("Delta", None, [], False, None, 0, None, None),
        ]
        RowHandler().create_rows(
            self.user,
            self.table,
            [
                {
                    self.name.db_column: name,
                    self.status.db_column: status.get(state),
                    self.tags.db_column: [tag[t] for t in tags],
                    self.paid.db_column: paid,
                    self.amount.db_column: amount,
                    self.rating.db_column: rating,
                    self.day.db_column: day,
                    # 22:30 UTC is already the next day in Riyadh.
                    self.moment.db_column: f"{day}T22:30:00Z" if day else None,
                    self.salary.db_column: salary,
                }
                for name, state, tags, paid, amount, rating, day, salary in self.rows
            ],
        )
        self.dashboard = data_fixture.create_dashboard_application(
            workspace=self.workspace
        )
        self.integration = data_fixture.create_local_jadawel_integration(
            authorized_user=self.user, application=self.dashboard
        )
        self.records = self.widget("records_list", field_ids=[self.name.id])
        self.configure(self.records, "local_jadawel_list_rows")

    @property
    def auth(self):
        return {"HTTP_AUTHORIZATION": f"JWT {self.token}"}

    def create_field(self, type_name, name, table=None, **kwargs):
        return FieldHandler().create_field(
            self.user, table or self.table, type_name, name=name, **kwargs
        )

    def widget(self, widget_type, **kwargs):
        return WidgetService().create_widget(
            self.user,
            widget_type,
            self.dashboard.id,
            title="Widget",
            description="",
            **kwargs,
        )

    def configure(self, widget, service_type, table=None, **kwargs):
        DashboardDataSourceService().update_data_source(
            self.user,
            widget.data_source_id,
            service_type_registry.get(service_type),
            table_id=(table or self.table).id,
            **kwargs,
        )

    def filter(self, filter_type, field, operator=None, widget=None, **kwargs):
        if operator:
            kwargs["operator"] = operator
        return self.widget(
            "filter",
            filter_type=filter_type,
            targets=[{"widget_id": (widget or self.records).id, "field_id": field.id}],
            **kwargs,
        )

    def dispatch(self, body=None, widget=None, token=None):
        return self.api_client.post(
            reverse(
                "api:dashboard:data_sources:dispatch",
                kwargs={"data_source_id": (widget or self.records).data_source_id},
            ),
            body,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token or self.token}",
        )

    def names(self, filter_widget, value, **extra):
        response = self.dispatch({"filters": {str(filter_widget.id): value}, **extra})
        assert response.status_code == HTTP_200_OK, response.json()
        return [row["Name"].split(" ")[0] for row in response.json()["results"]]

    def assert_refused(self, response):
        """The widget gets no numbers at all, rather than unfiltered ones, and the
        answer says neither why nor which field it is about."""

        assert response.status_code == HTTP_400_BAD_REQUEST, response.json()
        assert response.json() == {
            "error": "ERROR_DASHBOARD_FILTER_NOT_APPLIED",
            "detail": "A filter that is set can't be applied to this widget.",
        }

    def patch(self, widget, values, token=None):
        return self.api_client.patch(
            reverse("api:dashboard:widgets:item", kwargs={"widget_id": widget.id}),
            values,
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token or self.token}",
        )

    def create(self, values, dashboard=None, token=None):
        return self.api_client.post(
            reverse(
                "api:dashboard:widgets:list",
                kwargs={"dashboard_id": (dashboard or self.dashboard).id},
            ),
            {"title": "F", "description": "", "type": "filter", **values},
            format="json",
            HTTP_AUTHORIZATION=f"JWT {token or self.token}",
        )

    def share(self):
        return DashboardShareHandler().create_share(self.dashboard).slug

    def public_dispatch(self, slug, body, widget=None):
        return self.api_client.post(
            reverse(
                "api:arabase:public_dashboard_dispatch",
                kwargs={
                    "slug": slug,
                    "data_source_id": (widget or self.records).data_source_id,
                },
            ),
            body,
            format="json",
        )


@pytest.fixture
def board(data_fixture, api_client):
    with transaction.atomic():
        return Board(data_fixture, api_client)


ALL = ["Alpha", "Beta", "Gamma", "Delta"]


# --- what each type matches -------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filter_type,field,operator,value,expected",
    [
        ("choice", "status", "any_of", ["Open"], ["Alpha", "Gamma"]),
        ("choice", "status", "any_of", ["Open", "Closed"], ["Alpha", "Beta", "Gamma"]),
        ("choice", "status", "is", ["Closed"], ["Beta"]),
        ("choice", "status", "is", "Closed", ["Beta"]),
        ("choice", "status", "any_of", ["No such option"], []),
        ("choice", "status", "any_of", [], ALL),
        ("choice", "status", "any_of", None, ALL),
        ("choice", "tags", "any_of", ["Hot", "New"], ["Alpha", "Beta"]),
        ("choice", "tags", "is", ["New"], ["Alpha"]),
        ("choice", "paid", "any_of", ["true"], ["Alpha"]),
        ("choice", "paid", "is", ["false"], ["Beta", "Gamma", "Delta"]),
        ("choice", "paid", "any_of", ["Open"], []),
        ("text", "name", "contains", "ALPH", ["Alpha"]),
        ("text", "name", "contains", "50%", ["Gamma"]),
        ("text", "name", "contains", "%", ["Gamma"]),
        ("text", "name", "contains", "  ", ALL),
        ("text", "name", "is", "beta", ["Beta"]),
        ("text", "name", "is", "bet", []),
        ("number", "amount", "is", "10.5", ["Alpha"]),
        ("number", "amount", "at_least", "20", ["Beta", "Gamma"]),
        ("number", "amount", "at_most", "20", ["Alpha", "Beta"]),
        ("number", "amount", "between", {"from": "10.51", "to": "30"}, ALL[1:3]),
        ("number", "amount", "between", {"from": None, "to": "20"}, ALL[:2]),
        ("number", "amount", "between", {"from": None, "to": None}, ALL),
        ("number", "rating", "at_least", "1.5", ["Beta", "Gamma"]),
        ("number", "rating", "at_most", "1.5", ["Alpha", "Delta"]),
        ("number", "rating", "is", "1.5", []),
        ("number", "rating", "at_least", "9" * 40, []),
        ("date", "day", "is", "2026-01-20", ["Beta"]),
        ("date", "day", "between", {"from": "2026-01-10", "to": "2026-01-20"}, ALL[:2]),
        ("date", "day", "between", {"from": "2026-01-20"}, ["Beta", "Gamma"]),
    ],
)
def test_a_filter_keeps_the_matching_rows(
    board, filter_type, field, operator, value, expected
):
    widget = board.filter(filter_type, getattr(board, field), operator)
    assert board.names(widget, value) == expected


@pytest.mark.django_db
def test_a_day_starts_at_midnight_where_the_viewer_is(board):
    widget = board.filter("date", board.moment, "is")

    assert board.names(widget, "2026-01-10") == ["Alpha"]
    assert board.names(widget, "2026-01-11", timezone="Asia/Riyadh") == ["Alpha"]
    assert board.names(widget, "2026-01-10", timezone="Asia/Riyadh") == []
    # An unknown timezone is no reason to fail.
    assert board.names(widget, "2026-01-10", timezone="Mars/Base") == ["Alpha"]

    # A field that sets its own timezone shows its days in it, to everyone.
    FieldHandler().update_field(
        board.user, board.moment, date_force_timezone="Asia/Riyadh"
    )
    assert board.names(widget, "2026-01-11", timezone="America/New_York") == ["Alpha"]


@pytest.mark.django_db
def test_formula_fields_are_read_as_what_they_return(board):
    text = board.create_field("formula", "Loud", formula="upper(field('Name'))")
    number = board.create_field("formula", "Double", formula="field('Amount') * 2")
    flag = board.create_field("formula", "Big", formula="field('Amount') > 15")

    assert board.names(board.filter("text", text, "is"), "beta") == ["Beta"]
    assert board.names(board.filter("number", number, "at_most"), "21") == [
        "Alpha",
        "Delta",  # a formula reads an empty number as 0
    ]
    assert board.names(board.filter("choice", flag), ["true"]) == ["Beta", "Gamma"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "filter_type,field,operator,value",
    [
        ("choice", "status", "is", ["Open", "Closed"]),
        ("choice", "status", "any_of", [1]),
        ("choice", "status", "any_of", {"a": 1}),
        ("choice", "status", "any_of", ["x"] * 201),
        ("text", "name", "contains", ["a"]),
        ("text", "name", "contains", "a\x00"),
        ("text", "name", "contains", "a" * 256),
        ("number", "amount", "is", "abc"),
        ("number", "amount", "is", "NaN"),
        ("number", "amount", "is", True),
        ("number", "amount", "is", "1e999999"),
        ("number", "amount", "between", "5"),
        ("number", "amount", "between", {"from": "5", "to": "1"}),
        ("date", "day", "is", "10/01/2026"),
        ("date", "day", "is", "0001-01-01"),
        ("date", "day", "is", {"from": "2026-01-01"}),
    ],
)
def test_an_unreadable_value_is_refused(board, filter_type, field, operator, value):
    # Ignoring it would show everything, which looks like a filter that worked.
    widget = board.filter(filter_type, getattr(board, field), operator)
    response = board.dispatch({"filters": {str(widget.id): value}})
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_DASHBOARD_FILTER_VALUE_INVALID"


@pytest.mark.django_db
@pytest.mark.parametrize("filters", ["x", [1], {"a": 1}, {"-1": 1}, {"1" * 30: 1}])
def test_unreadable_filters_are_refused(board, filters):
    response = board.dispatch({"filters": filters})
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert response.json()["error"] == "ERROR_DASHBOARD_FILTER_VALUE_INVALID"


# --- every widget type --------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("widget_type", ["summary", "progress"])
def test_a_filter_changes_a_number_widget(board, widget_type):
    total = board.widget(widget_type)
    board.configure(
        total,
        "local_jadawel_aggregate_rows",
        field_id=board.amount.id,
        aggregation_type="sum",
    )
    status = board.filter("choice", board.status, widget=total)
    tags = board.filter("choice", board.tags, widget=total)

    def result(filters):
        response = board.dispatch({"filters": filters}, widget=total)
        assert response.status_code == HTTP_200_OK, response.json()
        return float(response.json()["result"])

    assert result({}) == 60.5
    assert result({status.id: ["Open"]}) == 40.5
    # A row with both of the chosen tags is counted once.
    assert result({tags.id: ["New", "Hot"]}) == 30.5
    # Two filters narrow together.
    assert result({tags.id: ["New", "Hot"], status.id: ["Open"]}) == 10.5


@pytest.mark.django_db
def test_a_filter_changes_a_chart(board):
    chart = board.widget("chart")
    board.configure(
        chart,
        chart.data_source.service.specific.get_type().type,
        service_aggregation_series=[
            {"field_id": board.amount.id, "aggregation_type": "sum"}
        ],
        service_aggregation_group_bys=[{"field_id": board.status.id}],
    )
    tags = board.filter("choice", board.tags, widget=chart)

    everything = board.dispatch(widget=chart).json()
    narrowed = board.dispatch({"filters": {tags.id: ["New", "Hot"]}}, widget=chart)
    assert narrowed.status_code == HTTP_200_OK, narrowed.json()

    def total(data):
        return sorted(
            float(value or 0) for value in data["result"]["series"][0]["data"]
        )

    assert total(everything) == [0, 20, 40.5]
    assert total(narrowed.json()) == [10.5, 20]


@pytest.mark.django_db
def test_a_filter_changes_upcoming_dates(board):
    upcoming = board.widget("upcoming_dates")
    board.configure(
        upcoming,
        LocalJadawelUpcomingRowsUserServiceType.type,
        date_field_id=board.day.id,
        days_ahead=365,
    )
    row = board.table.get_model().objects.first()
    day = (datetime.now(tz=timezone.utc) + timedelta(days=3)).date()
    RowHandler().update_rows(
        board.user, board.table, [{"id": row.id, board.day.db_column: str(day)}]
    )
    status = board.filter("choice", board.status, widget=upcoming)

    def names(value):
        response = board.dispatch({"filters": {status.id: value}}, widget=upcoming)
        return [row["Name"] for row in response.json()["results"]]

    assert "Alpha" in names(["Open"])
    assert "Alpha" not in names(["Closed"])


@pytest.mark.django_db
def test_text_widgets_and_filters_cannot_be_linked(board):
    text = board.widget("text")
    other = board.filter("text", board.name)
    for widget in (text, other):
        response = board.create(
            {
                "filter_type": "text",
                "targets": [{"widget_id": widget.id, "field_id": board.name.id}],
            }
        )
        assert response.status_code == HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_a_filter_never_loosens_the_widgets_own_filters(board, data_fixture):
    view = data_fixture.create_grid_view(table=board.table, user=board.user)
    data_fixture.create_view_filter(
        view=view, user=board.user, field=board.name, type="equal", value="Alpha"
    )
    board.configure(board.records, "local_jadawel_list_rows", view_id=view.id)
    status = board.filter("choice", board.status)

    assert board.names(status, ["Open"]) == ["Alpha"]
    assert board.names(status, ["Closed"]) == []


# --- only what an editor linked -----------------------------------------------


@pytest.mark.django_db
def test_only_the_linked_widget_changes(board):
    other = board.widget("records_list")
    board.configure(other, "local_jadawel_list_rows")
    status = board.filter("choice", board.status, widget=other)

    # The value has no meaning for a widget it is not linked to, readable or not.
    assert board.names(status, ["Open"]) == ALL
    assert board.names(status, {"odd": 1}) == ALL


@pytest.mark.django_db
def test_the_request_cannot_choose_the_field_or_the_comparison(board):
    status = board.filter("choice", board.status)
    body = {
        "filters": {str(status.id): ["Open"]},
        "field_id": board.salary.id,
        "operator": "at_least",
        "targets": [{"widget_id": board.records.id, "field_id": board.salary.id}],
        f"filter__field_{board.salary.id}__equal": "100",
    }
    names = [row["Name"] for row in board.dispatch(body).json()["results"]]
    assert names == ["Alpha", "Gamma 50%"]


@pytest.mark.django_db
def test_a_filter_of_another_dashboard_does_nothing(board, data_fixture, api_client):
    other = Board(data_fixture, api_client)
    theirs = other.filter("choice", other.status)
    # Even one that somehow points at this board's widget.
    FilterWidget.objects.filter(id=theirs.id).update(
        targets=[{"widget_id": board.records.id, "field_id": board.salary.id}],
        filter_type="number",
        operator="at_least",
    )
    assert board.names(theirs, "250") == ALL
    assert board.names(FilterWidget(id=999999), ["Open"]) == ALL


@pytest.mark.django_db
def test_an_outsider_can_neither_filter_nor_edit(board, data_fixture):
    _, token = data_fixture.create_user_and_token()
    status = board.filter("choice", board.status)

    response = board.dispatch({"filters": {status.id: ["Open"]}}, token=token)
    assert response.status_code in (HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED)
    assert "results" not in response.json()
    response = board.patch(status, {"targets": []}, token=token)
    assert response.status_code in (HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED)
    assert len(FilterWidget.objects.get(id=status.id).targets) == 1


@pytest.mark.django_db
def test_an_editor_links_only_this_dashboards_widgets_and_tables(
    board, data_fixture, api_client
):
    other = Board(data_fixture, api_client)
    for widget, field in [
        (other.records, other.status),  # another workspace's dashboard
        (board.records, other.status),  # another workspace's table
        (other.records, board.status),
        (board.records, board.amount),  # not something a choice can read
    ]:
        response = board.create(
            {"targets": [{"widget_id": widget.id, "field_id": field.id}]}
        )
        assert response.status_code == HTTP_400_BAD_REQUEST, response.json()
    # One field per widget: two would need a rule for how they combine.
    response = board.create(
        {
            "targets": [
                {"widget_id": board.records.id, "field_id": board.status.id},
                {"widget_id": board.records.id, "field_id": board.tags.id},
            ]
        }
    )
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert not FilterWidget.objects.filter(dashboard=board.dashboard).exists()


@pytest.mark.django_db
def test_a_comparison_must_fit_the_type(board):
    response = board.create({"filter_type": "text", "operator": "between"})
    assert response.status_code == HTTP_400_BAD_REQUEST
    assert board.create({"filter_type": "date"}).json()["operator"] == "between"


# --- hidden fields ------------------------------------------------------------


@pytest.fixture
def hide(monkeypatch):
    """Hides a field from a user, as the table access plugin does for a guest."""

    hidden = {}
    monkeypatch.setattr(
        links,
        "get_additional_hidden_field_ids",
        lambda user, table: set(hidden.get(user.id, ())),
    )
    return lambda user, field: hidden.setdefault(user.id, []).append(field.id)


@pytest.mark.django_db
def test_an_editor_cannot_link_a_field_they_do_not_see(board, hide):
    hide(board.user, board.salary)
    targets = [{"widget_id": board.records.id, "field_id": board.salary.id}]

    response = board.create({"filter_type": "number", "targets": targets})
    assert response.status_code == HTTP_400_BAD_REQUEST
    # The refusal is the one of a field that does not exist.
    missing = board.create(
        {
            "filter_type": "number",
            "targets": [{"widget_id": board.records.id, "field_id": 999999}],
        }
    )
    assert str(response.json()).replace(str(board.salary.id), "N") == str(
        missing.json()
    ).replace("999999", "N")


@pytest.mark.django_db
def test_a_filter_on_a_field_hidden_from_the_authorised_user_is_refused(
    board, hide, data_fixture
):
    salary = board.filter("number", board.salary, "at_least")
    assert board.names(salary, "250") == ["Gamma"]

    reader = data_fixture.create_user(workspace=board.workspace)
    board.integration.authorized_user = reader
    board.integration.save()
    hide(reader, board.salary)

    body = {"filters": {salary.id: "250"}}
    board.assert_refused(board.dispatch(body))
    assert salary.get_link_state()["widget_ids"] == []
    assert salary.get_link_state()["unavailable_widget_ids"] == [board.records.id]
    board.assert_refused(board.public_dispatch(board.share(), body))


@pytest.mark.django_db
def test_a_filter_on_a_field_hidden_from_the_viewer_is_refused(
    board, hide, data_fixture
):
    viewer, token = data_fixture.create_user_and_token(workspace=board.workspace)
    salary = board.filter("number", board.salary, "at_least")
    hide(viewer, board.salary)

    body = {"filters": {salary.id: "250"}}
    board.assert_refused(board.dispatch(body, token=token))
    assert len(board.dispatch(body).json()["results"]) == 1
    # Without a value there is nothing to apply.
    for empty in ({}, {"filters": {salary.id: None}}, {"filters": {salary.id: ""}}):
        assert len(board.dispatch(empty, token=token).json()["results"]) == 4

    def link_state(token):
        widgets = board.api_client.get(
            reverse(
                "api:dashboard:widgets:list",
                kwargs={"dashboard_id": board.dashboard.id},
            ),
            HTTP_AUTHORIZATION=f"JWT {token}",
        ).json()
        return next(w for w in widgets if w["id"] == salary.id)["link_state"]

    assert link_state(board.token)["widget_ids"] == [board.records.id]
    assert link_state(token)["widget_ids"] == []
    assert link_state(token)["unavailable_widget_ids"] == [board.records.id]


@pytest.mark.django_db
@pytest.mark.parametrize("source", ["public", "saved"])
def test_a_guest_never_gets_unfiltered_rows_as_filtered(board, data_fixture, source):
    """A count, rollup or formula over a table the guest wasn't granted is hidden from
    them, while a visitor who isn't signed in reads it as the authorised user does."""

    other = data_fixture.create_database_table(database=board.database)
    board.create_field("text", "Name", table=other, primary=True)
    link = board.create_field("link_row", "Clients", link_row_table=other)
    count = board.create_field("count", "Number", through_field_id=link.id)
    client = other.get_model().objects.create()
    row = board.table.get_model().objects.first()
    RowHandler().update_rows(
        board.user, board.table, [{"id": row.id, link.db_column: [client.id]}]
    )
    guest, token = data_fixture.create_user_and_token()
    TableGrant.objects.create(
        workspace_user=data_fixture.create_user_workspace(
            workspace=board.workspace,
            user=guest,
            permissions=WORKSPACE_USER_PERMISSION_GUEST,
        ),
        table=board.table,
        level=TableAccessLevel.VIEWER,
    )
    linked = board.filter("number", count, "at_least")
    status = board.filter("choice", board.status)
    slug = board.share()
    auth = {"HTTP_AUTHORIZATION": f"JWT {token}"}
    if source == "public":
        page = reverse("api:arabase:public_dashboard", kwargs={"slug": slug})
        dispatch = reverse(
            "api:arabase:public_dashboard_dispatch",
            kwargs={"slug": slug, "data_source_id": board.records.data_source_id},
        )
    else:
        saved = board.api_client.post(
            reverse("api:arabase:my_dashboards_add_link"),
            {
                "url": f"{settings.PUBLIC_WEB_FRONTEND_URL}/public/dashboard/{slug}",
                "password": "",
            },
            format="json",
            **auth,
        ).json()["id"]
        page = reverse(
            "api:arabase:my_dashboard_content", kwargs={"saved_dashboard_id": saved}
        )
        dispatch = reverse(
            "api:arabase:my_dashboard_dispatch",
            kwargs={
                "saved_dashboard_id": saved,
                "data_source_id": board.records.data_source_id,
            },
        )

    def states(**headers):
        widgets = board.api_client.get(page, **headers).json()["widgets"]
        return {w["id"]: w["link_state"] for w in widgets if w["type"] == "filter"}

    def send(filters, **headers):
        return board.api_client.post(
            dispatch, {"filters": filters}, format="json", **headers
        )

    board.assert_refused(send({linked.id: "1"}, **auth))
    assert states(**auth)[linked.id]["widget_ids"] == []
    assert states(**auth)[linked.id]["unavailable_widget_ids"] == [board.records.id]
    # What the guest may read still filters.
    assert states(**auth)[status.id]["widget_ids"] == [board.records.id]
    assert len(send({status.id: ["Open"]}, **auth).json()["results"]) == 2
    if source == "public":
        assert len(send({linked.id: "1"}).json()["results"]) == 1
        assert states()[linked.id]["widget_ids"] == [board.records.id]


# --- the public link ----------------------------------------------------------


@pytest.mark.django_db
def test_a_visitor_filters_by_linked_fields_only(board, api_client):
    status = board.filter("choice", board.status)
    slug = board.share()

    response = board.public_dispatch(slug, {"filters": {status.id: ["Closed"]}})
    assert response.status_code == HTTP_200_OK, response.json()
    # Filtering by a field does not start returning it.
    assert [set(row) - {"id", "order"} for row in response.json()["results"]] == [
        {"Name"}
    ]
    assert response.json()["results"][0]["Name"] == "Beta"

    unlinked = {f"filter__field_{board.salary.id}__equal": "100", "filters": {}}
    assert len(board.public_dispatch(slug, unlinked).json()["results"]) == 4

    bad = board.public_dispatch(slug, {"filters": {status.id: [1]}})
    assert bad.status_code == HTTP_400_BAD_REQUEST
    assert bad.json()["error"] == "ERROR_DASHBOARD_FILTER_VALUE_INVALID"

    # A signed-in member and a visitor get the same through the link.
    with_token = api_client.post(
        reverse(
            "api:arabase:public_dashboard_dispatch",
            kwargs={"slug": slug, "data_source_id": board.records.data_source_id},
        ),
        {"filters": {status.id: ["Closed"]}},
        format="json",
        **board.auth,
    )
    assert with_token.json() == response.json()


@pytest.mark.django_db
def test_the_public_page_does_not_name_the_linked_fields(board, api_client):
    status = board.filter("choice", board.status)
    slug = board.share()

    payload = api_client.get(
        reverse("api:arabase:public_dashboard", kwargs={"slug": slug})
    ).json()
    widget = next(w for w in payload["widgets"] if w["id"] == status.id)
    assert "targets" not in widget
    assert widget["link_state"] == {
        "widget_ids": [board.records.id],
        "unavailable_widget_ids": [],
        "options": [
            {"value": "Open", "color": "blue"},
            {"value": "Closed", "color": "red"},
        ],
    }
    assert board.status.db_column not in json.dumps(payload)


# --- My dashboards -------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("source", ["workspace", "link"])
def test_filters_work_in_my_dashboards(board, api_client, source):
    status = board.filter("choice", board.status)
    if source == "workspace":
        name, body = "workspace", {"dashboard_id": board.dashboard.id}
    else:
        url = f"{settings.PUBLIC_WEB_FRONTEND_URL}/public/dashboard/{board.share()}"
        name, body = "link", {"url": url, "password": ""}
    saved = api_client.post(
        reverse(f"api:arabase:my_dashboards_add_{name}"),
        body,
        format="json",
        **board.auth,
    ).json()

    response = api_client.post(
        reverse(
            "api:arabase:my_dashboard_dispatch",
            kwargs={
                "saved_dashboard_id": saved["id"],
                "data_source_id": board.records.data_source_id,
            },
        ),
        {"filters": {status.id: ["Closed"]}},
        format="json",
        **board.auth,
    )
    assert response.status_code == HTTP_200_OK, response.json()
    assert [row["Name"] for row in response.json()["results"]] == ["Beta"]


@pytest.mark.django_db
@responses.activate
def test_filters_are_passed_on_to_another_server(data_fixture, api_client):
    _, token = data_fixture.create_user_and_token()
    auth = {"HTTP_AUTHORIZATION": f"JWT {token}"}
    api = "https://other.example/api/arabase/public/dashboard/abc/"
    responses.get(
        api,
        json={
            "dashboard": {"id": 7, "name": "Theirs", "description": ""},
            "widgets": [],
            "data_sources": [{"id": 11, "type": "local_jadawel_aggregate_rows"}],
        },
    )
    responses.post(f"{api}dispatch/11/", json={"result": 5})
    added = api_client.post(
        reverse("api:arabase:my_dashboards_add_link"),
        {"url": "https://other.example/public/dashboard/abc", "password": ""},
        format="json",
        **auth,
    )
    assert added.status_code == HTTP_200_OK, added.json()
    url = reverse(
        "api:arabase:my_dashboard_dispatch",
        kwargs={
            "saved_dashboard_id": SavedDashboard.objects.get().id,
            "data_source_id": 11,
        },
    )
    body = {"filters": {"3": ["Open"]}, "timezone": "Asia/Riyadh"}
    api_client.post(url, {**body, "secret": "x"}, format="json", **auth)
    assert json.loads(responses.calls[-1].request.body) == body

    # What that server says about a filter reaches the widget too.
    refusal = {
        "error": "ERROR_DASHBOARD_FILTER_NOT_APPLIED",
        "detail": "Anything the other server says",
    }
    responses.replace(responses.POST, f"{api}dispatch/11/", json=refusal, status=400)
    refused = api_client.post(url, body, format="json", **auth)
    assert refused.status_code == HTTP_400_BAD_REQUEST
    assert refused.json()["error"] == "ERROR_DASHBOARD_FILTER_NOT_APPLIED"
    assert "Anything" not in refused.json()["detail"]

    calls = len(responses.calls)
    bad = api_client.post(url, {"filters": "x"}, format="json", **auth)
    assert bad.status_code == HTTP_400_BAD_REQUEST
    assert len(responses.calls) == calls


# --- fields and widgets that change --------------------------------------------


@pytest.mark.django_db
def test_a_filter_on_a_trashed_field_is_refused_until_it_is_restored(board):
    status = board.filter("choice", board.status)
    FieldHandler().delete_field(board.user, board.status)

    board.assert_refused(board.dispatch({"filters": {status.id: ["Open"]}}))
    assert board.names(status, []) == ALL
    assert status.get_link_state() == {
        "widget_ids": [],
        "unavailable_widget_ids": [board.records.id],
        "options": [],
    }
    # Saving something else keeps the link.
    response = board.patch(status, {"title": "State", "targets": status.targets})
    assert response.status_code == HTTP_200_OK, response.json()

    TrashHandler.restore_item(board.user, FieldTrashableItemType.type, board.status.id)
    assert board.names(status, ["Open"]) == ["Alpha", "Gamma"]
    assert status.get_link_state()["widget_ids"] == [board.records.id]


@pytest.mark.django_db
def test_a_filter_on_a_field_of_another_type_is_refused(board):
    status = board.filter("choice", board.status)
    FieldHandler().update_field(board.user, board.status, new_type_name="text")
    board.assert_refused(board.dispatch({"filters": {status.id: ["Open"]}}))
    assert status.get_link_state()["widget_ids"] == []


@pytest.mark.django_db
def test_a_filter_on_a_widget_that_moved_to_another_table_is_refused(
    board, data_fixture
):
    status = board.filter("choice", board.status)
    other = data_fixture.create_database_table(database=board.database)
    board.create_field("text", "Name", table=other, primary=True)
    board.configure(board.records, "local_jadawel_list_rows", table=other)
    board.assert_refused(board.dispatch({"filters": {status.id: ["Open"]}}))
    assert status.get_link_state()["widget_ids"] == []


@pytest.mark.django_db
def test_trashed_widgets_and_filters_do_nothing(board):
    status = board.filter("choice", board.status)
    WidgetService().delete_widget(board.user, board.records.id)
    assert status.get_link_state()["widget_ids"] == []
    assert status.get_link_state()["unavailable_widget_ids"] == []
    TrashHandler.restore_item(
        board.user, WidgetTrashableItemType.type, board.records.id
    )
    assert status.get_link_state()["widget_ids"] == [board.records.id]

    WidgetService().delete_widget(board.user, status.id)
    assert board.names(status, ["Open"]) == ALL


@pytest.mark.django_db
def test_changing_the_type_clears_the_links(board):
    status = board.filter("choice", board.status)
    response = board.patch(status, {"filter_type": "date"})
    assert response.status_code == HTTP_200_OK
    data = response.json()
    assert (data["filter_type"], data["operator"], data["targets"]) == (
        "date",
        "between",
        [],
    )


@pytest.mark.django_db
@pytest.mark.undo_redo
def test_links_can_be_undone_and_redone(board):
    status = board.filter("choice", board.status)
    before = list(status.targets)
    action_type_registry.get("update_widget").do(
        board.user, status.id, "filter", {"filter_type": "text"}
    )
    scope = [ApplicationActionScopeType.value(application_id=board.dashboard.id)]

    ActionHandler.undo(board.user, scope, "session-id")
    status.refresh_from_db()
    assert (status.filter_type, status.operator) == ("choice", "any_of")
    assert status.targets == before

    ActionHandler.redo(board.user, scope, "session-id")
    status.refresh_from_db()
    assert (status.filter_type, status.operator) == ("text", "contains")
    assert status.targets == []


# --- copies ---------------------------------------------------------------------


def export_workspace(board, files, config):
    # Opens its own transaction, with an isolation level.
    return CoreHandler().export_workspace_applications(board.workspace, files, config)


def imported_filter(dashboard):
    widget = FilterWidget.objects.get(dashboard=dashboard)
    return widget, widget.targets[0] if widget.targets else None


@pytest.mark.django_db
def test_a_duplicated_dashboard_filters_its_own_widgets(board):
    # Placed before the widget it is linked to, whose copy doesn't exist yet when the
    # filter is copied.
    status = board.filter("choice", board.status)
    FilterWidget.objects.filter(id=status.id).update(order="0.5")

    copy = CoreHandler().duplicate_application(board.user, board.dashboard)
    widget, target = imported_filter(copy)
    records = copy.widget_set.exclude(id=widget.id).get().specific

    assert target == {"widget_id": records.id, "field_id": board.status.id}
    response = board.dispatch({"filters": {widget.id: ["Closed"]}}, widget=records)
    assert len(response.json()["results"]) == 1


@pytest.mark.django_db(transaction=True)
def test_a_workspace_import_points_at_the_imported_fields(board, data_fixture):
    with transaction.atomic():
        status = board.filter("choice", board.status)
    config = ImportExportConfig(include_permission_data=False)
    files = BytesIO()
    exported = export_workspace(board, files, config)
    workspace = data_fixture.create_workspace(user=board.user)
    imported, mapping = CoreHandler().import_applications_to_workspace(
        workspace, exported, files, config
    )
    dashboard = next(
        a
        for a in imported
        if a.id != board.dashboard.id and hasattr(a.specific, "widget_set")
    )
    widget, target = imported_filter(dashboard)

    assert widget.id == mapping["dashboard_widgets"][status.id]
    assert target == {
        "widget_id": mapping["dashboard_widgets"][board.records.id],
        "field_id": mapping["database_fields"][board.status.id],
    }
    assert widget.get_link_state()["widget_ids"] == [target["widget_id"]]


@pytest.mark.django_db(transaction=True)
def test_an_import_drops_links_to_what_was_not_exported(board, data_fixture):
    with transaction.atomic():
        board.filter("choice", board.status)
        text = board.filter("text", board.name)
        FieldHandler().delete_field(board.user, board.status)
        WidgetService().delete_widget(board.user, text.id)
    config = ImportExportConfig(include_permission_data=False)
    files = BytesIO()
    exported = export_workspace(board, files, config)
    imported, _ = CoreHandler().import_applications_to_workspace(
        data_fixture.create_workspace(user=board.user), exported, files, config
    )
    dashboard = next(a for a in imported if hasattr(a.specific, "widget_set"))
    assert imported_filter(dashboard)[1] is None


@pytest.mark.django_db
def test_an_unknown_link_is_a_404_or_ignored_when_the_dashboard_is_gone(board):
    status = board.filter("choice", board.status)
    slug = board.share()
    CoreHandler().delete_application(board.user, board.dashboard)
    response = board.public_dispatch(slug, {"filters": {status.id: ["Open"]}})
    assert response.status_code == HTTP_404_NOT_FOUND
