from typing import Any, Dict

from django.contrib.auth.models import AbstractUser

from jadawel.contrib.integrations.slack.models import SlackBotIntegration
from jadawel.core.integrations.fields import HasSecretField, SecretField
from jadawel.core.integrations.registries import IntegrationType
from jadawel.core.integrations.types import IntegrationDict
from jadawel.core.models import Application


class SlackBotIntegrationType(IntegrationType):
    type = "slack_bot"
    model_class = SlackBotIntegration

    class SerializedDict(IntegrationDict):
        token: str

    serializer_field_names = ["has_token"]
    serializer_field_overrides = {"has_token": HasSecretField("token")}
    allowed_fields = ["token"]
    sensitive_fields = ["token"]
    secret_fields = ["token"]

    request_serializer_field_names = ["token"]
    request_serializer_field_overrides = {
        "token": SecretField(
            help_text="The Bot User OAuth Token. It's never returned, see "
            "`has_token`. On update, omit it or leave it empty to keep the stored "
            "token, and send `null` to clear it.",
        )
    }

    def prepare_values(
        self, values: Dict[str, Any], user: AbstractUser
    ) -> Dict[str, Any]:
        if "token" in values and values["token"] is None:
            values["token"] = ""  # nosec B105

        return super().prepare_values(values, user)

    def import_serialized(
        self,
        application: Application,
        serialized_values: Dict[str, Any],
        id_mapping: Dict,
        files_zip=None,
        storage=None,
        cache=None,
    ) -> SlackBotIntegration:
        """
        Imports a serialized integration. Ensures that if we're importing an exported
        integration (where `token` will be `None`), we set it to an empty string.
        """

        if serialized_values["token"] is None:
            serialized_values["token"] = ""  # nosec B105

        return super().import_serialized(
            application,
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )
