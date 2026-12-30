"""Data of an application that depends on who is signed in, for whoever isn't.

A filter or search with an empty value is skipped, so that an empty search box shows
everything. The details of a signed-out visitor are empty too, which made a data source
that shows "only my rows" (`email = get('user.email')`) return every row to them. Their
id is `0`, which gave them the rows of nobody, or of everybody else.
"""

import re

from jadawel.core.formula import JadawelFormulaObject
from jadawel.core.formula.types import JADAWEL_FORMULA_MODE_RAW

# The argument of `get('user.email')` or `get('data_source.12.0.id')`.
_USER_REGEX = re.compile(r"""["']user\.(\w+)""")
_DATA_SOURCE_REGEX = re.compile(r"""["']data_source\.(\d+)\.""")


def matches_nothing_for_visitor(formula, resolved_value, dispatch_context) -> bool:
    """
    Whether a filter or search must match nothing, because it's about the visitor and
    there is nothing to compare with.

    :param formula: The formula of the filter or search.
    :param resolved_value: What the formula resolved to.
    :param dispatch_context: The context used for the dispatch.
    """

    # Only the pages of an application have visitors. A dashboard has a request too,
    # but no page.
    page = getattr(dispatch_context, "page", None)
    visitor = getattr(
        getattr(dispatch_context, "request", None), "user_source_user", None
    )
    if page is None or visitor is None:
        return False

    if not str(resolved_value).strip():
        return _depends_on_visitor(formula, page, set())

    if visitor.is_authenticated:
        return False

    # A formula that checks whether someone is signed in has a value of its own for
    # when nobody is.
    details = _user_details(formula)
    return bool(details) and "is_authenticated" not in details


def _text(formula) -> str:
    formula = JadawelFormulaObject.to_formula(formula)
    if formula["mode"] == JADAWEL_FORMULA_MODE_RAW:
        return ""
    return formula["formula"] or ""


def _user_details(formula) -> set[str]:
    return set(_USER_REGEX.findall(_text(formula)))


def _depends_on_visitor(formula, page, seen: set[int]) -> bool:
    """
    Whether the formula reads the visitor, or a data source that does. The latter finds
    nothing for a signed-out visitor, so what is read from it is empty as well.
    """

    from jadawel.contrib.builder.data_sources.exceptions import DataSourceDoesNotExist
    from jadawel.contrib.builder.data_sources.handler import DataSourceHandler

    if _user_details(formula):
        return True

    for data_source_id in map(int, _DATA_SOURCE_REGEX.findall(_text(formula))):
        if data_source_id in seen:
            continue
        seen.add(data_source_id)
        try:
            data_source = DataSourceHandler().get_data_source_with_cache(
                page, data_source_id
            )
        except DataSourceDoesNotExist:
            continue
        if not data_source.service_id:
            continue
        service = data_source.service.specific
        if any(
            _depends_on_visitor(used_formula, page, seen)
            for used_formula in service.get_type().formula_generator(service)
        ):
            return True

    return False
