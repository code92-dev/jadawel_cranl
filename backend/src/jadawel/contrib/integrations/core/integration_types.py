from typing import Any, Dict

from jadawel.contrib.integrations.core.models import SMTPIntegration
from jadawel.core.integrations.fields import HasSecretField, SecretField
from jadawel.core.integrations.registries import IntegrationType
from jadawel.core.integrations.types import IntegrationDict


class SMTPIntegrationType(IntegrationType):
    type = "smtp"
    model_class = SMTPIntegration

    class SerializedDict(IntegrationDict):
        host: str
        port: int
        use_tls: bool
        username: str
        password: str

    serializer_field_names = ["host", "port", "use_tls", "username", "has_password"]
    serializer_field_overrides = {"has_password": HasSecretField("password")}
    allowed_fields = ["host", "port", "use_tls", "username", "password"]
    sensitive_fields = ["host", "port", "use_tls", "username", "password"]
    secret_fields = ["password"]
    secret_field_dependencies = {"password": ["host", "port", "use_tls"]}

    request_serializer_field_names = ["host", "port", "use_tls", "username", "password"]
    request_serializer_field_overrides = {
        "password": SecretField(
            help_text="The SMTP password. It's never returned, see `has_password`. "
            "On update, omit it or leave it empty to keep the stored password, and "
            "send `null` to clear it. It must be supplied again when the host, the "
            "port or the TLS setting changes."
        )
    }

    def deserialize_property(
        self, prop_name: str, value: Any, id_mapping: Dict[str, Any], **kwargs
    ) -> Any:
        """
        An export without sensitive data has none of the settings, and those that are
        required get their default.
        """

        if value is None and prop_name in ("host", "port", "use_tls"):
            field = SMTPIntegration._meta.get_field(prop_name)
            return field.get_default()

        return super().deserialize_property(prop_name, value, id_mapping, **kwargs)
