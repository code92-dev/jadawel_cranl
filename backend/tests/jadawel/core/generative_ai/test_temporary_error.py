from unittest.mock import patch

import httpx
import pytest
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)

from jadawel.core.generative_ai.exceptions import (
    GenerativeAIPromptError,
    TemporaryGenerativeAIPromptError,
)
from jadawel.core.generative_ai.generative_ai_model_types import (
    OpenAIGenerativeAIModelType,
)
from jadawel.core.generative_ai.http import UnsafeAIProviderAddress


def caused_by(error, cause):
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    "error,temporary",
    [
        (ModelHTTPError(429, "gpt"), True),
        (ModelHTTPError(408, "gpt"), True),
        (ModelHTTPError(503, "gpt"), True),
        (httpx.ReadTimeout("slow"), True),
        (httpx.ConnectError("refused"), True),
        (
            caused_by(
                ModelAPIError("gpt", "Connection error."), httpx.ConnectError("")
            ),
            True,
        ),
        (ModelHTTPError(400, "gpt"), False),
        (ModelHTTPError(401, "gpt"), False),
        (ModelHTTPError(404, "gpt"), False),
        (UnexpectedModelBehavior("Exceeded maximum retries"), False),
        (ValueError("bug"), False),
        (
            caused_by(httpx.ConnectError(""), UnsafeAIProviderAddress()),
            False,
        ),
    ],
)
def test_which_errors_are_temporary(error, temporary):
    model_type = OpenAIGenerativeAIModelType()

    with (
        patch.object(model_type, "get_ai_model", side_effect=error),
        pytest.raises(GenerativeAIPromptError) as raised,
    ):
        model_type.prompt("gpt", "Hello")

    assert isinstance(raised.value, TemporaryGenerativeAIPromptError) is temporary
