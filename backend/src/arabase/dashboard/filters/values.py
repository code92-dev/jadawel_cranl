"""Reading the values a viewer sends.

A value that cannot be read is refused rather than ignored. Ignoring it would answer
with the unfiltered data, which looks exactly like a filter that worked.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from arabase.dashboard.filters.exceptions import InvalidDashboardFilterValue
from arabase.dashboard.filters.types import (
    FILTER_TYPE_CHOICE,
    FILTER_TYPE_DATE,
    FILTER_TYPE_NUMBER,
    OPERATOR_BETWEEN,
    OPERATOR_IS,
)

MAX_FILTER_VALUES = 100
"""Filters one request may carry."""

MAX_CHOICES = 200
MAX_TEXT_LENGTH = 255
MAX_NUMBER_LENGTH = 60


def read_viewer_filters(data: Any) -> Dict[str, Any]:
    """
    Reads the body of a dispatch request into the dispatch context's arguments.

    The values themselves are read by `parse_filter_value` once their filter is known.
    A value of a filter that does not exist (any more) is dropped there, because a page
    left open outlives the filters an editor deletes.

    :param data: The request body. `{"filters": {"<filter widget id>": value},
        "timezone": "Asia/Riyadh"}`; both are optional, and so is the body.
    :raises InvalidDashboardFilterValue: When `filters` is not such a mapping.
    """

    if not isinstance(data, dict):
        return {}

    filters = data.get("filters") or {}
    if not isinstance(filters, dict) or len(filters) > MAX_FILTER_VALUES:
        raise InvalidDashboardFilterValue("filters must map filter ids to values.")

    values = {}
    for key, value in filters.items():
        key = str(key)
        if not (key.isascii() and key.isdigit() and len(key) <= 9):
            raise InvalidDashboardFilterValue("filters must map filter ids to values.")
        values[int(key)] = value

    return {"viewer_filters": values, "viewer_timezone": _timezone(data)}


def _timezone(data: dict) -> Optional[ZoneInfo]:
    """The viewer's timezone. Days start in it for fields that don't set their own."""

    name = data.get("timezone")
    if not isinstance(name, str) or not name or len(name) > 64:
        return None
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - unknown names raise several kinds of errors
        return None


def parse_filter_value(filter_type: str, operator: str, value: Any) -> Any:
    """
    Reads one filter's value.

    :return: A list of names for a choice, a string for a text, a `Decimal` or `date`
        for one number or day, a `(from, to)` pair for a range, of which one side may
        be None. None when the filter is not set.
    :raises InvalidDashboardFilterValue: When the value is not of that shape.
    """

    if value is None or value == "" or value == [] or value == {}:
        return None

    if filter_type == FILTER_TYPE_CHOICE:
        return _parse_choices(operator, value)

    if filter_type in (FILTER_TYPE_NUMBER, FILTER_TYPE_DATE):
        parse = _parse_number if filter_type == FILTER_TYPE_NUMBER else _parse_date
        if operator != OPERATOR_BETWEEN:
            return parse(value)
        if not isinstance(value, dict):
            raise InvalidDashboardFilterValue("A range needs a from and a to.")
        start, end = parse(value.get("from")), parse(value.get("to"))
        if start is None and end is None:
            return None
        if start is not None and end is not None and start > end:
            raise InvalidDashboardFilterValue("The range ends before it starts.")
        return start, end

    return _parse_text(value).strip() or None


def _parse_choices(operator: str, value: Any) -> list:
    names = value if isinstance(value, list) else [value]
    if len(names) > (1 if operator == OPERATOR_IS else MAX_CHOICES):
        raise InvalidDashboardFilterValue("Too many choices.")
    return [_parse_text(name) for name in names]


def _parse_text(value: Any) -> str:
    # PostgreSQL text cannot hold a NUL.
    if not isinstance(value, str) or len(value) > MAX_TEXT_LENGTH or "\x00" in value:
        raise InvalidDashboardFilterValue("Expected a short text.")
    return value


def _parse_number(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    text = str(value)
    if (
        isinstance(value, bool)
        or not isinstance(value, (str, int, float))
        or len(text) > MAX_NUMBER_LENGTH
    ):
        raise InvalidDashboardFilterValue("Expected a number.")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise InvalidDashboardFilterValue("Expected a number.") from exc
    # "1e999999" is short to send and a million digits to compare with.
    if not number.is_finite() or abs(number.adjusted()) > MAX_NUMBER_LENGTH:
        raise InvalidDashboardFilterValue("Expected a number.")
    return number


def _parse_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        day = date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidDashboardFilterValue("Expected a date like 2026-12-30.") from exc
    # Leaves room for the next midnight and for timezones at either end.
    if not 1000 <= day.year <= 9000:
        raise InvalidDashboardFilterValue("The date is out of range.")
    return day
