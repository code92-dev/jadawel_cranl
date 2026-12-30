from typing import Any, Dict

from django.contrib.auth.models import AbstractUser

from rest_framework import serializers

from jadawel.api.exceptions import RequestBodyValidationException
from jadawel.api.utils import validate_data
from jadawel.api.workspaces.serializers import get_generative_ai_settings_serializer
from jadawel.contrib.integrations.ai.models import AIIntegration
from jadawel.contrib.integrations.utils import is_url_address_allowed
from jadawel.core.integrations.exceptions import IntegrationCredentialRequired
from jadawel.core.integrations.registries import IntegrationType
from jadawel.core.integrations.types import IntegrationDict
from jadawel.core.models import Application
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
)

AI_SETTINGS_SECRET = "api_key"
# The settings that hold the address of the server of a provider.
AI_SETTINGS_ADDRESSES = ["base_url", "host"]
# The settings that have no influence on where the key is sent.
AI_SETTINGS_NON_TARGETS = {AI_SETTINGS_SECRET, "models"}


class AISettingsResponseField(serializers.JSONField):
    """
    Returns the settings of the providers with each write-only `api_key` replaced by a
    `has_api_key` boolean.
    """

    def to_representation(self, value):
        return {
            provider: (
                {
                    **{k: v for k, v in settings.items() if k != AI_SETTINGS_SECRET},
                    f"has_{AI_SETTINGS_SECRET}": bool(settings.get(AI_SETTINGS_SECRET)),
                }
                if isinstance(settings, dict)
                else settings
            )
            for provider, settings in (value or {}).items()
        }


class AIIntegrationType(IntegrationType):
    """
    Integration type for connecting to generative AI providers. Allows users to either
    inherit workspace-level AI settings (default) or override them per integration. If
    a provider key is not present in ai_settings, it inherits from workspace settings.
    If present, it overrides with the specified values.
    """

    type = "ai"
    model_class = AIIntegration

    class SerializedDict(IntegrationDict):
        ai_settings: Dict[str, Any]

    serializer_field_names = ["ai_settings"]
    allowed_fields = ["ai_settings"]
    sensitive_fields = ["ai_settings"]

    serializer_field_overrides = {
        "ai_settings": AISettingsResponseField(
            required=False,
            default=dict,
            help_text="Per-provider AI settings overrides. If a provider key is not "
            "present, workspace settings are inherited. If present, these values "
            "override workspace settings. The `api_key` is write-only and is returned "
            "as `has_api_key`. Structure: "
            '{"openai": {"has_api_key": true, "models": [...], "organization": ""}, '
            "...}",
        ),
    }

    request_serializer_field_names = ["ai_settings"]
    request_serializer_field_overrides = {
        "ai_settings": serializers.JSONField(
            required=False,
            help_text="Per-provider AI settings overrides. On update, omit the "
            "`api_key` of a provider or leave it empty to keep the stored one. It must "
            "be supplied again when another setting of that provider than `models` "
            "changes.",
        ),
    }

    def prepare_values(
        self, values: Dict[str, Any], user: AbstractUser
    ) -> Dict[str, Any]:
        """
        Prepare and validate the AI settings before saving. Uses the same validation as
        workspace-level AI settings. Converts comma-separated models strings to arrays.
        """

        if "ai_settings" not in values:
            values["ai_settings"] = {}

        # Validate ai_settings using the same serializer as workspace settings
        # because it should allow to override the same settings.
        if values["ai_settings"]:
            validated_settings = validate_data(
                get_generative_ai_settings_serializer(),
                values["ai_settings"],
                return_validated=True,
            )
            values["ai_settings"] = validated_settings

            for provider_type, provider_settings in validated_settings.items():
                for name in AI_SETTINGS_ADDRESSES:
                    address = provider_settings.get(name)
                    if address and not is_url_address_allowed(address):
                        raise RequestBodyValidationException(
                            {
                                "ai_settings": [
                                    {
                                        "error": f"The {name} of {provider_type} can't "
                                        "point to a private address.",
                                        "code": "private_address",
                                    }
                                ]
                            }
                        )

        return super().prepare_values(values, user)

    def prepare_values_for_update(
        self, values: Dict[str, Any], user: AbstractUser, instance: AIIntegration
    ) -> Dict[str, Any]:
        """
        Copies the stored `api_key` into each provider whose new settings don't have
        one, because the API never returns it. Omitting the provider removes its key.

        :raises IntegrationCredentialRequired: If a setting that may decide where the
            key is sent changes without the key being supplied again.
        """

        if "ai_settings" not in values:
            # Not the `prepare_values` of this class, as it resets the settings.
            return super().prepare_values(values, user)

        values = self.prepare_values(values, user)
        for provider_type, provider_settings in (values["ai_settings"] or {}).items():
            stored_settings = instance.ai_settings.get(provider_type)
            if (
                provider_settings.get(AI_SETTINGS_SECRET)
                or not isinstance(stored_settings, dict)
                or not stored_settings.get(AI_SETTINGS_SECRET)
            ):
                continue

            # An omitted setting changes too, for example to the default server.
            for name in sorted(
                {*provider_settings, *stored_settings} - AI_SETTINGS_NON_TARGETS
            ):
                if (provider_settings.get(name) or "") != (
                    stored_settings.get(name) or ""
                ):
                    raise IntegrationCredentialRequired(
                        f"{provider_type}.{AI_SETTINGS_SECRET}", name
                    )

            provider_settings[AI_SETTINGS_SECRET] = stored_settings[AI_SETTINGS_SECRET]

        return values

    def get_dispatch_settings(
        self, integration: AIIntegration, provider_type: str
    ) -> Dict[str, Any]:
        """
        Get the settings to call a provider with. Same as `get_provider_settings`, but
        safe to use for a request to a server that a workspace member chose.

        :raises ServiceImproperlyConfiguredDispatchException: If the server is on the
            internal network.
        """

        provider_settings = self.get_provider_settings(integration, provider_type)

        for name in AI_SETTINGS_ADDRESSES:
            address = provider_settings.get(name)
            if address and not is_url_address_allowed(address):
                raise ServiceImproperlyConfiguredDispatchException(
                    f"The {name} of the AI provider can't point to a private address."
                )

        if provider_settings.get("base_url") and not provider_settings.get(
            AI_SETTINGS_SECRET
        ):
            # Without a key, the model type falls back to the one of the workspace or
            # of the instance, which must not be sent to this server.
            return {**provider_settings, AI_SETTINGS_SECRET: "no-key"}  # nosec B105

        return provider_settings

    def get_provider_settings(
        self, integration: AIIntegration, provider_type: str
    ) -> Dict[str, Any]:
        """
        Get all settings for a specific provider, either from integration
        settings or from workspace settings as fallback.
        """

        # Check if provider has overrides in integration settings
        if provider_type in integration.ai_settings:
            provider_settings = integration.ai_settings[provider_type]
            if isinstance(provider_settings, dict):
                return provider_settings

        # Fall back to workspace settings
        workspace = integration.application.workspace
        if workspace is None:
            return {}
        workspace_settings = workspace.generative_ai_models_settings or {}
        return workspace_settings.get(provider_type, {})

    def is_provider_overridden(
        self, integration: AIIntegration, provider_type: str
    ) -> bool:
        """
        Check if a provider is overridden in the integration settings.
        """

        return provider_type in integration.ai_settings

    def import_serialized(
        self,
        application: Application,
        serialized_values: Dict[str, Any],
        id_mapping: Dict,
        files_zip=None,
        storage=None,
        cache=None,
    ) -> AIIntegration:
        if cache is None:
            cache = {}

        # AI settings are sensitive data, the serialized data will set it `None`.
        serialized_values["ai_settings"] = serialized_values["ai_settings"] or {}

        return super().import_serialized(
            application,
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )

    def export_serialized(
        self,
        instance: AIIntegration,
        import_export_config=None,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        """
        Export the AI integration with materialized settings. When publishing, copy
        workspace-level AI settings into the integration so it doesn't depend on
        workspace (which will be None in published workflows).
        """

        serialized = super().export_serialized(
            instance,
            import_export_config=import_export_config,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )

        # When publishing (is_publishing=True), materialize workspace settings into the
        # integration so published workflows don't lose access to settings. This is
        # because the published workflow does not have access to the workspace.
        if import_export_config and import_export_config.is_publishing:
            workspace = instance.application.workspace
            if workspace and workspace.generative_ai_models_settings:
                materialized_settings = dict(serialized.get("ai_settings", {}))
                for (
                    provider_type,
                    workspace_provider_settings,
                ) in workspace.generative_ai_models_settings.items():
                    if provider_type not in materialized_settings:
                        materialized_settings[provider_type] = (
                            workspace_provider_settings
                        )

                serialized["ai_settings"] = materialized_settings

        return serialized
