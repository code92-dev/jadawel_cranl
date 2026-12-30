from abc import ABC
from itertools import chain
from typing import Any, Dict, List, Optional, Set, Type, TypeVar

from django.contrib.auth.models import AbstractUser

from jadawel.core.registry import (
    CustomFieldsInstanceMixin,
    CustomFieldsRegistryMixin,
    EasyImportExportMixin,
    Instance,
    ModelInstanceMixin,
    ModelRegistryMixin,
    Registry,
)

from .exceptions import IntegrationCredentialRequired
from .models import Integration
from .types import IntegrationDictSubClass, IntegrationSubClass


class IntegrationType(
    ModelInstanceMixin[Integration],
    EasyImportExportMixin[IntegrationSubClass],
    CustomFieldsInstanceMixin,
    Instance,
    ABC,
):
    SerializedDict: Type[IntegrationDictSubClass]
    parent_property_name = "application"
    id_mapping_name = "integrations"

    # The write-only fields. The API must not return them: list a `HasSecretField` in
    # `serializer_field_names` instead.
    secret_fields: List[str] = []

    # For each secret field, the fields that decide where the secret is sent. Changing
    # one of them requires the secret to be supplied again, otherwise somebody who
    # can't read a stored secret could have it sent to a server of their choice.
    secret_field_dependencies: Dict[str, List[str]] = {}

    """
    An integration type define a specific integration with a given external service.
    """

    def enhance_queryset(self, queryset):
        """
        Allow to enhance the queryset when querying the integration mainly to improve
        performances.
        """

        return queryset

    def prepare_values(
        self, values: Dict[str, Any], user: AbstractUser
    ) -> Dict[str, Any]:
        """
        The prepare_values hook gives the possibility to change the provided values
        that just before they are going to be used to create or update the instance. For
        example if an ID is provided, it can be converted to a model instance. Or to
        convert a certain date string to a date object. It's also an opportunity to add
        specific validations.

        :param values: The provided values.
        :param user: The user on whose behalf the change is made.
        :return: The updated values.
        """

        return values

    def prepare_values_for_update(
        self, values: Dict[str, Any], user: AbstractUser, instance: Integration
    ) -> Dict[str, Any]:
        """
        Same as `prepare_values`, but for the update of an existing instance. The API
        never returns a secret, so one that is omitted or empty keeps the stored value.
        `None` clears it.

        :param values: The provided values.
        :param user: The user on whose behalf the change is made.
        :param instance: The integration that is going to be updated.
        :raises IntegrationCredentialRequired: If a field that decides where a stored
            secret is sent changes without the secret being supplied again.
        :return: The updated values.
        """

        for secret in self.secret_fields:
            if values.get(secret) == "":
                values.pop(secret)

            if secret in values or not getattr(instance, secret):
                continue

            for target in self.secret_field_dependencies.get(secret, []):
                if target in values and values[target] != getattr(instance, target):
                    raise IntegrationCredentialRequired(secret, target)

        return self.prepare_values(values, user)

    def get_action_log_excluded_fields(self) -> Set[str]:
        """
        Returns the fields whose values must not be stored in the action log: the
        sensitive ones, the secrets, and what decides where a secret is sent.
        """

        targets = chain.from_iterable(self.secret_field_dependencies.values())
        return {*self.sensitive_fields, *self.secret_fields, *targets}

    def serialize_property(
        self,
        integration: Integration,
        prop_name: str,
        files_zip=None,
        storage=None,
        cache=None,
    ):
        if prop_name == "order":
            return str(integration.order)

        return super().serialize_property(
            integration, prop_name, files_zip=files_zip, storage=storage, cache=cache
        )

    def import_serialized(
        self,
        parent: Any,
        serialized_values: Dict[str, Any],
        id_mapping: Dict[str, Any],
        files_zip=None,
        storage=None,
        cache=None,
    ) -> IntegrationSubClass:
        return super().import_serialized(
            parent,
            serialized_values,
            id_mapping,
            files_zip=files_zip,
            storage=storage,
            cache=cache,
        )

    def after_import(self, user: AbstractUser, instance: Integration) -> None:
        """
        Hook to trigger any post import logic.
        """

    def get_context_data(self, instance: Integration) -> Optional[Dict]:
        """
        Get all the context data for an integration that is required by the editor to
        configure a service.

        :return: Context data
        """

        return None


IntegrationTypeSubClass = TypeVar("IntegrationTypeSubClass", bound=IntegrationType)


class IntegrationTypeRegistry(
    ModelRegistryMixin[IntegrationSubClass, IntegrationTypeSubClass],
    Registry[IntegrationTypeSubClass],
    CustomFieldsRegistryMixin,
):
    """
    Contains all the integration types.
    """

    name = "integration"


integration_type_registry: IntegrationTypeRegistry = IntegrationTypeRegistry()
