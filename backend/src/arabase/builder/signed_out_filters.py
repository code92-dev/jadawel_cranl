"""Data of an application that depends on who is signed in, for a signed-out visitor.

A filter or search with an empty value is skipped, so that an empty search box shows
everything. The details of a signed-out visitor are empty too, which made a data source
that shows "only my rows" (`email = get('user.email')`) return every row to them.
"""

import re

from jadawel.core.formula import JadawelFormulaObject
from jadawel.core.formula.types import JADAWEL_FORMULA_MODE_RAW

# The argument of `get('user.email')` or `get('data_source.12.0.id')`.
_PATH_REGEX = re.compile(r"""["'](?:(user)|data_source\.(\d+))\.""")


def is_unknown_to_signed_out_visitor(formula, resolved_value, dispatch_context) -> bool:
    """
    Whether a value is empty because the visitor isn't signed in, in which case it must
    match nothing instead of being skipped.

    :param formula: The formula of the filter or search.
    :param resolved_value: What the formula resolved to.
    :param dispatch_context: The context used for the dispatch.
    """

    if str(resolved_value).strip():
        return False

    # Only the pages of an application have visitors. A dashboard has a request too,
    # but no page.
    page = getattr(dispatch_context, "page", None)
    visitor = getattr(
        getattr(dispatch_context, "request", None), "user_source_user", None
    )
    if page is None or visitor is None or visitor.is_authenticated:
        return False

    return _depends_on_visitor(formula, page, set())


def _depends_on_visitor(formula, page, seen: set[int]) -> bool:
    """
    Whether the formula reads the visitor, or a data source that does. The latter finds
    nothing for a signed-out visitor, so what is read from it is empty as well.
    """

    from jadawel.contrib.builder.data_sources.exceptions import DataSourceDoesNotExist
    from jadawel.contrib.builder.data_sources.handler import DataSourceHandler

    formula = JadawelFormulaObject.to_formula(formula)
    if formula["mode"] == JADAWEL_FORMULA_MODE_RAW:
        return False

    for reads_visitor, data_source_id in _PATH_REGEX.findall(formula["formula"] or ""):
        if reads_visitor:
            return True
        data_source_id = int(data_source_id)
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
