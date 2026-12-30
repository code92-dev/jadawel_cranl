from typing import Any, Dict, Optional

from jadawel.contrib.builder.data_sources.handler import DataSourceHandler
from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.data_sources.operations import (
    RestoreDataSourceOperationType,
)
from jadawel.contrib.builder.data_sources.signals import (
    data_source_created,
    data_source_deleted,
)
from jadawel.core.models import TrashEntry
from jadawel.core.trash.registries import TrashableItemType


class DataSourceTrashableItemType(TrashableItemType):
    type = "builder_data_source"
    model_class = DataSource

    def get_parent(self, trashed_item: DataSource) -> Optional[Any]:
        return trashed_item.page

    def get_name(self, trashed_item: DataSource) -> str:
        return trashed_item.name

    def trash(self, item_to_trash: DataSource, requesting_user, trash_entry):
        super().trash(item_to_trash, requesting_user, trash_entry)
        DataSourceHandler().clear_data_source_cache(item_to_trash.id)
        data_source_deleted.send(
            self,
            data_source_id=item_to_trash.id,
            page=item_to_trash.page,
            user=requesting_user,
        )

    def restore(self, trashed_item: DataSource, trash_entry: TrashEntry):
        """
        Another data source may have taken the name in the meantime, in which case the
        restored one gets a free name.
        """

        siblings = DataSource.objects.filter(page_id=trashed_item.page_id)
        if siblings.filter(name=trashed_item.name).exists():
            trashed_item.name = DataSourceHandler().find_unused_data_source_name(
                trashed_item.page, trashed_item.name
            )
            trashed_item.save(update_fields=["name"])

        super().restore(trashed_item, trash_entry)
        DataSourceHandler().clear_data_source_cache(trashed_item.id)

        next_data_source = (
            siblings.filter(order__gt=trashed_item.order).order_by("order").first()
        )
        data_source_created.send(
            self,
            data_source=trashed_item,
            user=None,
            before_id=next_data_source.id if next_data_source else None,
        )

    def permanently_delete_item(
        self,
        trashed_item: DataSource,
        trash_item_lookup_cache: Dict[str, Any] = None,
    ):
        DataSourceHandler().delete_data_source(trashed_item)

    def get_restore_operation_type(self) -> str:
        return RestoreDataSourceOperationType.type
