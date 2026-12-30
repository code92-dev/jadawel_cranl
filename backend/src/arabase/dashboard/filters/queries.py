"""Turning a filter value into a condition on one table."""

import math
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional
from zoneinfo import ZoneInfo

from django.db import models
from django.db.models import Q

from arabase.dashboard.filters.types import (
    FILTER_TYPE_CHOICE,
    FILTER_TYPE_DATE,
    FILTER_TYPE_NUMBER,
    OPERATOR_AT_LEAST,
    OPERATOR_AT_MOST,
    OPERATOR_BETWEEN,
    OPERATOR_CONTAINS,
    is_boolean_field,
)
from arabase.integrations.local_jadawel.date_columns import (
    field_tzinfo,
    is_datetime_column,
)
from jadawel.contrib.database.fields.models import SelectOption

NOTHING = Q(pk__in=[])


def filter_condition(
    model, field, filter_type: str, operator: str, value: Any, tzinfo: Any = None
) -> Q:
    """
    :param model: The table model the field belongs to.
    :param field: The specific field, of a kind `filter_type` can read.
    :param value: What `parse_filter_value` returned, not None.
    :param tzinfo: The viewer's timezone.
    """

    if filter_type == FILTER_TYPE_CHOICE:
        return _choice_condition(model, field, value)
    if filter_type == FILTER_TYPE_NUMBER:
        return _number_condition(model, field, *_bounds(operator, value))
    if filter_type == FILTER_TYPE_DATE:
        return _date_condition(model, field, *_bounds(operator, value), tzinfo)

    lookup = "icontains" if operator == OPERATOR_CONTAINS else "iexact"
    return Q(**{f"{field.db_column}__{lookup}": value})


def _bounds(operator: str, value: Any) -> tuple[Any, Any]:
    if operator == OPERATOR_BETWEEN:
        return value
    if operator == OPERATOR_AT_LEAST:
        return value, None
    if operator == OPERATOR_AT_MOST:
        return None, value
    return value, value


def _choice_condition(model, field, names: list[str]) -> Q:
    """
    Choices are matched by name, not by option id: one filter can change widgets on
    several tables, and each table has select options of its own.
    """

    column = field.db_column
    if is_boolean_field(field):
        chosen = [name == "true" for name in names if name in ("true", "false")]
        return Q(**{f"{column}__in": chosen}) if chosen else NOTHING

    option_ids = list(
        SelectOption.objects.filter(field_id=field.id, value__in=names).values_list(
            "id", flat=True
        )
    )
    if not option_ids:
        return NOTHING
    if field.get_type().type == "multiple_select":
        # A subquery, because joining the options would count and sum a row once for
        # each of the chosen options it has.
        return Q(
            pk__in=model.objects.filter(**{f"{column}__in": option_ids}).values("pk")
        )
    return Q(**{f"{column}__in": option_ids})


def _number_condition(
    model, field, start: Optional[Decimal], end: Optional[Decimal]
) -> Q:
    column = field.db_column
    if isinstance(model._meta.get_field(column), models.IntegerField):
        # Django cuts a decimal down to an integer for an integer column, which would
        # make "at least 2.5" include 2.
        start = None if start is None else math.ceil(start)
        end = None if end is None else math.floor(end)
        if start is not None and end is not None and start > end:
            return NOTHING

    condition = Q()
    if start is not None:
        condition &= Q(**{f"{column}__gte": start})
    if end is not None:
        condition &= Q(**{f"{column}__lte": end})
    return condition


def _date_condition(model, field, start, end, viewer_timezone) -> Q:
    """
    Both days are included. On a column with a time a day runs from midnight to
    midnight: in the field's own timezone if it sets one, otherwise the viewer's.
    """

    column = field.db_column
    condition = Q()
    if is_datetime_column(model, field):
        tzinfo = field_tzinfo(field) or viewer_timezone or timezone.utc
        if start is not None:
            condition &= Q(**{f"{column}__gte": _midnight(start, tzinfo)})
        if end is not None:
            condition &= Q(
                **{f"{column}__lt": _midnight(end + timedelta(days=1), tzinfo)}
            )
        return condition

    if start is not None:
        condition &= Q(**{f"{column}__gte": start})
    if end is not None:
        condition &= Q(**{f"{column}__lte": end})
    return condition


def _midnight(day, tzinfo: ZoneInfo | timezone) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tzinfo)
