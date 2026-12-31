"""The texts in the history of workflow runs that a client can translate.

What goes wrong in a run is stored as an English text. A text made with `run_message` also
knows its code and the values in it. Those are stored next to it, and the web frontend
makes the text in the language of the reader (`runMessage` in its locales). The stored
text is for old entries, for codes a client doesn't know, and for other API clients.
"""

import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple, Union

from django.core.exceptions import ValidationError
from django.utils import translation

# What core, Django and the REST framework say without a code, by the code they get
# here. A name in braces is a value of the translation, and `{_}` is left out of it.
KNOWN_TEXTS: Dict[str, Tuple[str, ...]] = {
    "field_value_error": ('Value error for field "{field}": {error}',),
    "row_not_found": ("The row with id {id} does not exist.",),
    "row_breaks_rule": ("The row with id {id} violates a field constraint.",),
    "no_rows_found": ("No rows found",),
    "setting_property": ('property "{name}"',),
    "setting_field": ('field "{name}"',),
    "setting_header": ('header "{name}"', "'{name}' header"),
    "setting_query_parameter": ('query parameter "{name}"',),
    "setting_form_data": ('form data "{name}"',),
    "setting_branch": ('edge "{name}" condition',),
    "value_required": (
        "This field is required.",
        "This field may not be null.",
        "This field may not be blank.",
        "The value is required",
        "A valid String is required.",
        "A non empty value is required.",
    ),
    "value_invalid": (
        "Enter a valid value.",
        "This value does not match the required pattern.",
    ),
    "value_wrong_kind": (
        "Expected an integer or an object with an 'id' field",
        "The provided value should be a valid integer or string",
        "The provided value must be a list of valid integer or string",
        "This provided value must be a list, an integer or a string.",
        "The provided value should be a list of valid string or objects containing a "
        "value property.",
        "The provided link row values {_} are not valid integer or string.",
        "The value for field {_} is not a valid list of dictionaries",
    ),
    "value_not_a_number": (
        "A valid number is required.",
        "The value for field {_} is not a valid number",
        "Value '{_}' is not a valid number or convertible to a number.",
    ),
    "value_not_an_integer": (
        "A valid integer is required.",
        "The value must be an integer or convertible to an integer.",
    ),
    "value_negative": ("The value for field {_} cannot be negative.",),
    "value_too_small": ("Ensure this value is greater than or equal to {min}.",),
    "value_too_large": ("Ensure this value is less than or equal to {max}.",),
    "value_too_many_digits": (
        "Ensure that there are no more than {count} digits in total.",
    ),
    "value_too_many_decimals": (
        "Ensure that there are no more than {count} decimal places.",
    ),
    "value_too_many_whole_digits": (
        "Ensure that there are no more than {count} digits before the decimal point.",
    ),
    "value_not_a_boolean": (
        "Must be a valid boolean.",
        "Value is not a valid boolean or convertible to a boolean.",
    ),
    "value_not_a_text": ("Not a valid string.",),
    "value_null_character": ("Null characters are not allowed.",),
    "value_too_long": ("Ensure this field has no more than {count} characters.",),
    "value_not_an_email": ("Enter a valid email address.",),
    "value_not_a_url": ("Enter a valid URL.",),
    "value_not_a_date": (
        "Date has wrong format. Use one of these formats instead: {_}.",
        "Expected a date but got a datetime.",
        "Value cannot be converted to a date.",
        "The provided string could not converted to a date.",
        "The value should be a date/time string, date object or datetime object.",
    ),
    "value_not_a_date_time": (
        "Datetime has wrong format. Use one of these formats instead: {_}.",
        "Expected a datetime but got a date.",
        "Value cannot be converted to a datetime.",
    ),
    "value_not_a_duration": (
        "The value {_} is not a valid duration.",
        "'{_}' is not a valid duration. Expected format: {_}",
        "Value cannot be converted to a duration.",
    ),
    "value_duration_too_long": ("Value {_} is too large. The maximum is {_}.",),
    "value_not_an_option": (
        '"{value}" is not a valid choice.',
        "The provided value {value} is not a valid option.",
        "The provided select option value '{value}' is not a valid select option.",
    ),
    "values_not_options": (
        "The provided select option values [{values}] are not valid select options.",
    ),
    "value_not_a_member": ("The provided user id [{id}] is not a valid collaborator.",),
    "values_not_members": (
        "The provided user ids [{ids}] are not valid collaborators.",
    ),
    "value_not_a_list": (
        'Expected a list of items but got type "{_}".',
        "The provided value must be a list.",
        "This value must be a list or a string.",
    ),
    "value_mixed_list": ("All list values must be same type.",),
    "value_not_an_object": ("Value cannot be converted to a dict.",),
    "value_not_json": (
        "Value must be valid JSON.",
        "Value is not valid JSON.",
        "Value is not a JSON.",
        "Value cannot be converted to a JSON value.",
    ),
    "one_linked_row": ("This link row field only accept one relationship.",),
    "linked_row_name_not_found": (
        "The value '{name}' is an invalid value for the primary field of the linked "
        "table.",
        "The provided text value '{name}' doesn't match any row in the linked table.",
    ),
    "linked_row_name_unsupported": (
        "The primary field type '{_}' of the linked table doesn't support text values.",
    ),
    "file_name_invalid": (
        "The user file name is invalid.",
        "A name property is required for all values of the list.",
    ),
    "files_not_found": ("The user files [{names}] do not exist.",),
    "files_not_images": (
        "The user files [{names}] are not images and cannot be embedded.",
    ),
    "too_many_images": ("A rich text value can reference at most {count} images.",),
    "file_unreachable": ("The file {name} couldn't be reached.",),
    "file_too_large": ("The file {name} is too large.",),
    "file_failed": (
        "The file {name} couldn't be processed for unknown reason: {error}",
    ),
}


class RunMessage(str):
    """An English text with what is needed to translate it as `details`."""

    details: Optional[Dict[str, Any]]


def _get_details(value: Any) -> Any:
    if isinstance(value, RunMessage):
        return value.details
    if isinstance(value, (list, tuple)):
        return [_get_details(item) for item in value]
    if isinstance(value, int) and abs(value) < 2**53:
        return value
    # Also a number that JavaScript would round.
    return str(value)


def _get_text(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return " ".join(str(item) for item in value)
    return str(value)


def run_message(code: str, text: str, **values: Any) -> RunMessage:
    """
    :param code: The key of the translation.
    :param text: The English text, with the names of the values in braces.
    :param values: What is filled in: numbers, texts, other messages, or a list of
        those. The one called `count` decides the plural form of the translation.
    """

    message = RunMessage(
        text.format(**{name: _get_text(value) for name, value in values.items()})
    )
    message.details = {
        "code": code,
        "values": {name: _get_details(value) for name, value in values.items()},
    }
    return message


@lru_cache(maxsize=None)
def _get_known_patterns() -> List[Tuple[str, "re.Pattern[str]"]]:
    def to_pattern(text: str) -> "re.Pattern[str]":
        literal, *rest = re.split(r"\{(\w+)\}", text)
        pattern = re.escape(literal)
        for name, literal in zip(rest[::2], rest[1::2]):
            value = "(?:.*?)" if name == "_" else f"(?P<{name}>.*?)"
            pattern += value + re.escape(literal)
        return re.compile(pattern, re.DOTALL)

    return [
        (code, to_pattern(text))
        for code, texts in KNOWN_TEXTS.items()
        for text in texts
    ]


def known_message(text: str) -> Union[str, RunMessage]:
    """
    Returns the text with its code and values if it is one of `KNOWN_TEXTS`. The text
    has to be in English.
    """

    for code, pattern in _get_known_patterns():
        match = pattern.fullmatch(text)
        if match is None:
            continue
        values: Dict[str, Any] = match.groupdict()
        if "error" in values:
            values["error"] = known_message(values["error"])
        if "count" in values:
            values["count"] = int(values["count"])
        message = RunMessage(text)
        message.details = {
            "code": code,
            "values": {name: _get_details(value) for name, value in values.items()},
        }
        return message
    return text


def message_of(error: Exception) -> Union[str, RunMessage]:
    """Returns the English text of an exception, with its details if it has them."""

    source = next(iter(error.args), None)
    if isinstance(source, RunMessage):
        return source
    # Django only translates its texts here, to the default language of the server.
    with translation.override("en"):
        if isinstance(error, ValidationError):
            return known_message(" ".join(error.messages))
        return known_message(str(error))


def message_fields(message: str) -> Dict[str, Any]:
    """Returns the values of the fields a history entry stores the message in."""

    return {
        "message": str(message),
        "message_details": getattr(message, "details", None),
    }


def stored_message(history) -> RunMessage:
    """Returns the message of a history entry, to store it or use it in another one."""

    message = RunMessage(history.message)
    message.details = history.message_details
    return message
