"""The texts in the history of workflow runs that a client can translate.

What goes wrong in a run is stored as an English text. A text made with `run_message` also
knows its code and the values in it. Those are stored next to it, and the web frontend
makes the text in the language of the reader (`runMessage` in its locales). The stored
text is for old entries, for codes a client doesn't know, and for other API clients.
"""

from typing import Any, Dict, Optional, Union

from django.core.exceptions import ValidationError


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


def message_of(error: Exception) -> Union[str, RunMessage]:
    """Returns the text of an exception, with its details if it was raised with them."""

    source = next(iter(error.args), None)
    if isinstance(source, RunMessage):
        return source
    if isinstance(error, ValidationError):
        return " ".join(error.messages)
    return str(error)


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
