from typing import Any, Dict, Optional

from jadawel.core.integrations.handler import IntegrationHandler
from jadawel.core.integrations.models import Integration
from jadawel.core.integrations.operations import RestoreIntegrationOperationType
from jadawel.core.integrations.signals import (
    integration_created,
    integration_deleted,
)
from jadawel.core.models import TrashEntry
from jadawel.core.trash.registries import TrashableItemType


class IntegrationTrashableItemType(TrashableItemType):
    type = "integration"
    model_class = Integration

    def get_parent(self, trashed_item: Integration) -> Optional[Any]:
        return trashed_item.application

    def get_name(self, trashed_item: Integration) -> str:
        return trashed_item.name

    def trash(self, item_to_trash: Integration, requesting_user, trash_entry):
        super().trash(item_to_trash, requesting_user, trash_entry)
        integration_deleted.send(
            self,
            integration_id=item_to_trash.id,
            application=item_to_trash.application,
            user=requesting_user,
        )

    def restore(self, trashed_item: Integration, trash_entry: TrashEntry):
        super().restore(trashed_item, trash_entry)

        next_integration = (
            Integration.objects.filter(
                application_id=trashed_item.application_id,
                order__gt=trashed_item.order,
            )
            .order_by("order", "id")
            .first()
        )
        integration_created.send(
            self,
            integration=IntegrationHandler().get_integration(trashed_item.id),
            user=None,
            before_id=next_integration.id if next_integration else None,
        )

    def permanently_delete_item(
        self,
        trashed_item: Integration,
        trash_item_lookup_cache: Dict[str, Any] = None,
    ):
        IntegrationHandler().delete_integration(trashed_item)

    def get_restore_operation_type(self) -> str:
        return RestoreIntegrationOperationType.type
