"""The filter types, how each can compare, and the fields each can read."""

FILTER_TYPE_CHOICE = "choice"
FILTER_TYPE_TEXT = "text"
FILTER_TYPE_NUMBER = "number"
FILTER_TYPE_DATE = "date"
FILTER_TYPE_CHOICES = [
    (FILTER_TYPE_CHOICE, "Choice"),
    (FILTER_TYPE_TEXT, "Text"),
    (FILTER_TYPE_NUMBER, "Number"),
    (FILTER_TYPE_DATE, "Date"),
]

OPERATOR_IS = "is"
OPERATOR_ANY_OF = "any_of"
OPERATOR_CONTAINS = "contains"
OPERATOR_AT_LEAST = "at_least"
OPERATOR_AT_MOST = "at_most"
OPERATOR_BETWEEN = "between"
OPERATOR_CHOICES = [
    (OPERATOR_IS, "Is"),
    (OPERATOR_ANY_OF, "Is any of"),
    (OPERATOR_CONTAINS, "Contains"),
    (OPERATOR_AT_LEAST, "At least"),
    (OPERATOR_AT_MOST, "At most"),
    (OPERATOR_BETWEEN, "Between"),
]

OPERATORS_BY_TYPE = {
    FILTER_TYPE_CHOICE: (OPERATOR_ANY_OF, OPERATOR_IS),
    FILTER_TYPE_TEXT: (OPERATOR_CONTAINS, OPERATOR_IS),
    FILTER_TYPE_NUMBER: (
        OPERATOR_BETWEEN,
        OPERATOR_IS,
        OPERATOR_AT_LEAST,
        OPERATOR_AT_MOST,
    ),
    FILTER_TYPE_DATE: (OPERATOR_BETWEEN, OPERATOR_IS),
}
"""The operators of each type; the first is its default. The frontend offers the same
list (`web-frontend/modules/arabase/dashboard/filters.js`)."""

_TYPE_BY_FIELD_TYPE = {
    "single_select": FILTER_TYPE_CHOICE,
    "multiple_select": FILTER_TYPE_CHOICE,
    "boolean": FILTER_TYPE_CHOICE,
    "text": FILTER_TYPE_TEXT,
    "long_text": FILTER_TYPE_TEXT,
    "url": FILTER_TYPE_TEXT,
    "email": FILTER_TYPE_TEXT,
    "phone_number": FILTER_TYPE_TEXT,
    "number": FILTER_TYPE_NUMBER,
    "rating": FILTER_TYPE_NUMBER,
    "autonumber": FILTER_TYPE_NUMBER,
    "date": FILTER_TYPE_DATE,
    "created_on": FILTER_TYPE_DATE,
    "last_modified": FILTER_TYPE_DATE,
}

_FORMULA_FIELD_TYPES = ("formula", "count", "rollup")

_TYPE_BY_FORMULA_TYPE = {
    "text": FILTER_TYPE_TEXT,
    "char": FILTER_TYPE_TEXT,
    "url": FILTER_TYPE_TEXT,
    "number": FILTER_TYPE_NUMBER,
    "date": FILTER_TYPE_DATE,
    "boolean": FILTER_TYPE_CHOICE,
}


def filter_type_for_field(field) -> str | None:
    """
    The filter type that can read a field, or None when no filter can.

    Link rows, collaborators, files, lookups and durations have none: they hold lists
    or other tables' values, which none of the four kinds of value compares with.

    :param field: The specific field.
    """

    field_type = field.get_type().type
    if field_type in _FORMULA_FIELD_TYPES:
        return _TYPE_BY_FORMULA_TYPE.get(field.formula_type)
    return _TYPE_BY_FIELD_TYPE.get(field_type)


def is_boolean_field(field) -> bool:
    return "boolean" in (field.get_type().type, getattr(field, "formula_type", None))
