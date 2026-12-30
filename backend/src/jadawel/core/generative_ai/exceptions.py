import httpx

from jadawel.core.exceptions import InstanceTypeDoesNotExist

from .http import UnsafeAIProviderAddress


class GenerativeAITypeDoesNotExist(InstanceTypeDoesNotExist):
    """Raised when trying to get a generative AI type that does not exist."""


class ModelDoesNotBelongToType(Exception):
    """Raised when trying to get a model that does not belong to the type."""

    def __init__(self, model_name, *args, **kwargs):
        self.model_name = model_name
        super().__init__(*args, **kwargs)


class GenerativeAIPromptError(Exception):
    """Raised when an error occurs while prompting the model."""


class TemporaryGenerativeAIPromptError(GenerativeAIPromptError):
    """
    Raised when the same prompt can succeed a little later: the provider couldn't be
    reached, took too long, refused because of a rate limit or failed itself.
    """


def is_temporary_error(exc: Exception) -> bool:
    """
    Whether an exception of a provider SDK means that the provider is unavailable for
    now, instead of that it refused the request or gave an unusable answer.

    :param exc: The exception raised by the provider SDK.
    """

    causes = [exc]
    while cause := causes[-1].__cause__:
        causes.append(cause)

    if any(isinstance(cause, UnsafeAIProviderAddress) for cause in causes):
        return False

    for cause in causes:
        status_code = getattr(cause, "status_code", None)
        if isinstance(status_code, int):
            return status_code in (408, 429) or status_code >= 500

    return any(
        isinstance(
            cause,
            (
                httpx.TimeoutException,
                httpx.NetworkError,
                httpx.RemoteProtocolError,
                ConnectionError,
                TimeoutError,
            ),
        )
        for cause in causes
    )


def get_user_friendly_error_message(exc: Exception) -> str:
    """
    Extract a concise, user-facing message from a provider SDK exception.

    Provider SDKs (OpenAI, Anthropic, Mistral) include metadata like
    status_code and model_name in their ``__str__`` output. Users only
    care about the human-readable body/message part.

    :param exc: The exception raised by the provider SDK.
    :return: A concise error message suitable for displaying to users.
    """

    # OpenAI / Anthropic APIStatusError exposes a `.body` dict or string
    # with the actual error message from the provider.
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        msg = body.get("message") or body.get("error", {}).get("message")
        if msg:
            return str(msg)
    if isinstance(body, str) and body:
        return body

    # The SDKs only say that the connection failed.
    cause = exc
    while cause := cause.__cause__:
        if isinstance(cause, UnsafeAIProviderAddress):
            return str(cause)

    # Fallback: use the full string representation.
    return str(exc)
