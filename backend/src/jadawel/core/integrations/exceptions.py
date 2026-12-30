from rest_framework import status
from rest_framework.exceptions import APIException


class IntegrationDoesNotExist(Exception):
    """Raised when trying to get an integration that doesn't exist."""


class IntegrationNotInSameApplication(Exception):
    """
    Raised when trying to order integrations that that don't belong to the same
    application.
    """


class IntegrationCredentialRequired(APIException):
    """
    Raised when a setting that decides where a stored secret is sent changes without
    the secret being supplied again in the same request.
    """

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, secret: str, target: str):
        super().__init__(
            {
                "error": "ERROR_INTEGRATION_CREDENTIAL_REQUIRED",
                "detail": f"`{secret}` must be supplied again when `{target}` changes.",
            }
        )
