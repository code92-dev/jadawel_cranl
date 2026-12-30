"""The first interactive page: a small app for customers and their invoices.

An empty Page view offers it as a starting point. Creating it makes two tables
with sample rows next to the page's own table, writes the app into the page and
*asks* for the rights the app needs. Nothing is granted here: the person approves
the request on the same screen as for any other page.

``customers_invoices.html`` is the app, in Arabic and English. It finds its
fields by name; the names it was made with sit in one JSON block at its top.
``customers_invoices.json`` holds those names and the sample rows.
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from django.contrib.auth.models import AbstractUser
from django.db import transaction

from arabase.views.models import HtmlPageView
from jadawel.contrib.database.fields.handler import FieldHandler
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.models import Database
from jadawel.contrib.database.operations import CreateTableDatabaseTableOperationType
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.table.handler import TableHandler
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.table.signals import table_created
from jadawel.contrib.database.views.actions import UpdateViewActionType
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.handler import CoreHandler

STARTER = Path(__file__).parent / "customers_invoices"
DEFAULT_LANGUAGE = "en"
NAMES_BLOCK = re.compile(
    r'(<script type="application/json" id="names">)(.*?)(</script>)', re.S
)
RIGHTS = ["read", "add", "edit"]


class PageNotEmpty(Exception):
    """The starter only goes into a page nobody has written yet."""


def load_starter() -> dict:
    return json.loads(STARTER.with_suffix(".json").read_text(encoding="utf-8"))


def starter_html(names: dict) -> str:
    """The app, looking for its fields under the given names."""

    html = STARTER.with_suffix(".html").read_text(encoding="utf-8")
    block = json.dumps(names, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return NAMES_BLOCK.sub(lambda m: f"{m[1]}\n{block}\n{m[3]}", html, count=1)


def _create_table(
    user: AbstractUser, database: Database, name: str, fields: list[tuple]
) -> tuple[Table, dict[str, Field]]:
    """A table whose first field is the primary text field, in the given order."""

    handler = TableHandler()
    (primary_key, primary_name, _type, _values), *rest = fields
    table = handler.create_table_and_fields(
        user,
        database,
        name=handler.find_unused_table_name(database, name),
        fields=[(primary_name, "text", {})],
    )
    made = {primary_key: table.field_set.get(primary=True).specific}
    for key, field_name, type_name, values in rest:
        made[key] = FieldHandler().create_field(
            user, table, type_name, name=field_name, **values
        )
    return table, made


def _options(names: list[str], colors: list[str]) -> dict:
    return {
        "select_options": [
            {"value": value, "color": color} for value, color in zip(names, colors)
        ]
    }


def _option_ids(field: Field) -> list[int]:
    return list(field.select_options.order_by("order").values_list("id", flat=True))


def _create_rows(
    user: AbstractUser, table: Table, fields: dict[str, Field], rows: list[dict]
) -> list:
    return (
        RowHandler()
        .create_rows(
            user,
            table,
            [
                {fields[key].db_column: value for key, value in row.items()}
                for row in rows
            ],
            send_realtime_update=False,
            send_webhook_events=False,
        )
        .created_rows
    )


@transaction.atomic
def create_page_starter(user: AbstractUser, view_id: int, language: str) -> list[Table]:
    """Fill an empty page with the app and make the two tables it works on.

    :raises ViewDoesNotExist: if the page is missing or not open to this person.
    :raises PageNotEmpty: if the page already holds a document.
    """

    from arabase.views.app.handler import PageAppHandler

    # Locked, so pressing the button twice cannot make the tables twice.
    view = ViewHandler().get_view_as_user(
        user,
        view_id,
        HtmlPageView,
        base_queryset=HtmlPageView.objects.select_for_update(of=("self",)),
    )
    if view.html.strip():
        raise PageNotEmpty()
    database = view.table.database
    CoreHandler().check_permissions(
        user,
        CreateTableDatabaseTableOperationType.type,
        workspace=database.workspace,
        context=database,
    )

    starter = load_starter()
    texts = starter["languages"].get(language, starter["languages"][DEFAULT_LANGUAGE])
    names = texts["names"]
    customer, invoice, status = names["customer"], names["invoice"], names["status"]

    customers, customer_fields = _create_table(
        user,
        database,
        texts["tables"]["customers"],
        [
            ("name", customer["name"], "text", {}),
            ("phone", customer["phone"], "phone_number", {}),
            ("email", customer["email"], "email", {}),
            (
                "city",
                customer["city"],
                "single_select",
                _options(texts["cities"], starter["city_colors"]),
            ),
            ("notes", customer["notes"], "long_text", {}),
        ],
    )
    invoices, invoice_fields = _create_table(
        user,
        database,
        texts["tables"]["invoices"],
        [
            ("number", invoice["number"], "text", {}),
            (
                "customer",
                invoice["customer"],
                "link_row",
                {"link_row_table": customers, "has_related_field": True},
            ),
            ("issued", invoice["issued"], "date", {"date_format": "EU"}),
            ("due", invoice["due"], "date", {"date_format": "EU"}),
            ("amount", invoice["amount"], "number", {"number_decimal_places": 2}),
            (
                "status",
                invoice["status"],
                "single_select",
                _options(
                    list(status.values()),
                    [starter["status_colors"][key] for key in status],
                ),
            ),
            ("notes", invoice["notes"], "long_text", {}),
        ],
    )

    cities = _option_ids(customer_fields["city"])
    customer_rows = _create_rows(
        user,
        customers,
        customer_fields,
        [
            {
                "name": name,
                "phone": f"05000001{number:02d}",
                "email": f"billing{number}@example.com",
                "city": cities[city],
            }
            for number, (name, city) in enumerate(texts["customers"], start=1)
        ],
    )
    # Dates count back from today, so the figures and the chart have something to
    # show whenever the app is made.
    today = date.today()
    statuses = dict(zip(status, _option_ids(invoice_fields["status"])))
    _create_rows(
        user,
        invoices,
        invoice_fields,
        [
            {
                "number": f"INV-{number:04d}",
                "customer": [customer_rows[owner].id],
                "issued": today - timedelta(days=age),
                "due": today - timedelta(days=age - term),
                "amount": amount,
                "status": statuses[state],
            }
            for number, (owner, age, term, amount, state) in enumerate(
                starter["invoices"], start=1
            )
        ],
    )

    view = UpdateViewActionType.do(user, view, html=starter_html(names))
    PageAppHandler().request(
        user,
        view,
        {
            "kit": True,
            "tables": [
                {"key": "customers", "table_id": customers.id, "rights": RIGHTS},
                {"key": "invoices", "table_id": invoices.id, "rights": RIGHTS},
            ],
            "screens": [
                {"key": key, "title": title} for key, title in texts["screens"].items()
            ],
        },
        via="starter",
    )
    for table in (customers, invoices):
        table_created.send(create_page_starter, table=table, user=user)
    return [customers, invoices]
