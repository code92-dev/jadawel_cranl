import json
import re
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from django.utils import translation

import pytest

from arabase.run_messages import (
    KNOWN_TEXTS,
    known_message,
    message_fields,
    message_of,
    run_message,
)


def _option(value):
    return "value_not_an_option", {"value": value}


def test_a_message_keeps_its_code_and_values():
    row = run_message("row_error", "Row {row}: {error}", row=2, error="No {braces}")
    message = run_message("rows_failed", "{errors} Nothing.", errors=[row, row])

    assert message == "Row 2: No {braces} Row 2: No {braces} Nothing."
    details = {"code": "row_error", "values": {"row": 2, "error": "No {braces}"}}
    assert message_fields(message) == {
        "message": str(message),
        "message_details": {
            "code": "rows_failed",
            "values": {"errors": [details, details]},
        },
    }
    assert type(message_fields(message)["message"]) is str


def test_a_number_javascript_would_round_is_a_text():
    message = run_message("x", "{a} {b}", a=2**53, b=5)

    assert message.details["values"] == {"a": str(2**53), "b": 5}


@pytest.mark.parametrize("error_class", [ValueError, ValidationError])
def test_the_message_of_an_exception(error_class):
    message = run_message("x", "Text")

    assert message_of(error_class(message)) is message
    assert message_fields(message_of(error_class("Plain"))) == {
        "message": "Plain",
        "message_details": None,
    }


def test_every_code_has_a_translation():
    """The frontend shows the stored English text for a code it doesn't know."""

    root = Path(__file__).parents[3]
    locale = root / "web-frontend/modules/arabase/locales/en.json"
    if not locale.exists():
        pytest.skip("The frontend isn't here.")

    codes = set(KNOWN_TEXTS)
    for path in (root / "backend/src").rglob("*.py"):
        codes |= set(
            re.findall(r'\brun_message\(\s*"(\w+)"', path.read_text(encoding="utf-8"))
        )
    translated = json.loads(locale.read_text(encoding="utf-8"))["runMessage"]
    assert len(codes) > 50
    assert codes == set(translated)


@pytest.mark.parametrize(
    "text,code,values",
    [
        ("A valid number is required.", "value_not_a_number", {}),
        ("The value for field 7 is not a valid number", "value_not_a_number", {}),
        (
            "Ensure that there are no more than 2 decimal places.",
            "value_too_many_decimals",
            {"count": 2},
        ),
        ("The provided value عاجل is not a valid option.", *_option("عاجل")),
        ('"a\nb" is not a valid choice.', *_option("a\nb")),
        (
            "The provided select option values ['a', 'b'] are not valid select options.",
            "values_not_options",
            {"values": "'a', 'b'"},
        ),
        ('property "rows"', "setting_property", {"name": "rows"}),
        (
            'Value error for field "عدد": A valid number is required.',
            "field_value_error",
            {"field": "عدد", "error": {"code": "value_not_a_number", "values": {}}},
        ),
        (
            'Value error for field "عدد": Something new.',
            "field_value_error",
            {"field": "عدد", "error": "Something new."},
        ),
    ],
)
def test_the_code_of_a_known_text(text, code, values):
    """Core and its libraries raise plain texts."""

    message = known_message(text)

    assert message == text
    assert message.details == {"code": code, "values": values}


@pytest.mark.parametrize("text", ["", "Something new.", "Say: No rows found"])
def test_an_unknown_text_has_no_code(text):
    assert message_fields(known_message(text)) == {
        "message": text,
        "message_details": None,
    }


def test_the_message_of_an_error_is_english_in_every_language():
    with translation.override("ar"):
        message = message_of(ValidationError(EmailValidator.message, code="invalid"))

    assert message == "Enter a valid email address."
    assert message.details["code"] == "value_not_an_email"
