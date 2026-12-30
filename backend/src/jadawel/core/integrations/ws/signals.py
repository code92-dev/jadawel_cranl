from typing import Any, Dict, Optional

from django.contrib.auth.models import AbstractUser
from django.db import transaction
from django.dispatch import receiver

from jadawel.api.integrations.serializers import IntegrationSerializer
from jadawel.core.integrations import signals
from jadawel.core.integrations.models import Integration
from jadawel.core.integrations.object_scopes import IntegrationObjectScopeType
from jadawel.core.integrations.operations import (
    ListIntegrationsApplicationOperationType,
    ReadIntegrationOperationType,
)
from jadawel.core.integrations.registries import integration_type_registry
from jadawel.core.models import Application
from jadawel.core.object_scopes import ApplicationObjectScopeType
from jadawel.ws.tasks import broadcast_to_permitted_users


def _broadcast_integration(
    integration: Integration, user: Optional[AbstractUser], payload: Dict[str, Any]
):
    # The same representation as the API gives, which leaves the secrets out.
    payload["integration"] = integration_type_registry.get_serializer(
        integration, IntegrationSerializer
    ).data
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            integration.application.workspace_id,
            ReadIntegrationOperationType.type,
            IntegrationObjectScopeType.type,
            integration.id,
            payload,
            getattr(user, "web_socket_id", None),
        )
    )


def _broadcast_to_application(
    application: Application, user: Optional[AbstractUser], payload: Dict[str, Any]
):
    transaction.on_commit(
        lambda: broadcast_to_permitted_users.delay(
            application.workspace_id,
            ListIntegrationsApplicationOperationType.type,
            ApplicationObjectScopeType.type,
            application.id,
            {"application_id": application.id, **payload},
            getattr(user, "web_socket_id", None),
        )
    )


@receiver(signals.integration_created)
def integration_created(sender, integration, user, before_id=None, **kwargs):
    _broadcast_integration(
        integration, user, {"type": "integration_created", "before_id": before_id}
    )


@receiver(signals.integration_updated)
def integration_updated(sender, integration, user, **kwargs):
    _broadcast_integration(integration, user, {"type": "integration_updated"})


@receiver(signals.integration_deleted)
def integration_deleted(sender, integration_id, application, user, **kwargs):
    _broadcast_to_application(
        application,
        user,
        {"type": "integration_deleted", "integration_id": integration_id},
    )


@receiver(signals.integration_moved)
def integration_moved(sender, integration, before, user, **kwargs):
    _broadcast_to_application(
        integration.application,
        user,
        {
            "type": "integration_moved",
            "integration_id": integration.id,
            "before_id": before.id if before else None,
        },
    )
