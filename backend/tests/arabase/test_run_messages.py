import json
import re
from pathlib import Path

from django.core.exceptions import ValidationError

import pytest

from arabase.run_messages import message_fields, message_of, run_message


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

    codes = set()
    for path in (root / "backend/src").rglob("*.py"):
        codes |= set(
            re.findall(r'\brun_message\(\s*"(\w+)"', path.read_text(encoding="utf-8"))
        )
    translated = json.loads(locale.read_text(encoding="utf-8"))["runMessage"]
    assert len(codes) > 50
    assert codes == set(translated)
