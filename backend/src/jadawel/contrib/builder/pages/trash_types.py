from typing import Any, Optional

from jadawel.contrib.builder.handler import BuilderHandler
from jadawel.contrib.builder.pages.handler import PageHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.pages.operations import RestorePageOperationType
from jadawel.contrib.builder.pages.signals import page_created, page_deleted
from jadawel.core.models import TrashEntry
from jadawel.core.trash.registries import TrashableItemType


class PageTrashableItemType(TrashableItemType):
    type = "builder_page"
    model_class = Page

    def get_parent(self, trashed_item: Page) -> Optional[Any]:
        return trashed_item.builder

    def get_name(self, trashed_item: Page) -> str:
        return trashed_item.name

    def trash(self, item_to_trash: Page, requesting_user, trash_entry: TrashEntry):
        super().trash(item_to_trash, requesting_user, trash_entry)
        page_deleted.send(
            self,
            builder=item_to_trash.builder,
            page_id=item_to_trash.id,
            user=requesting_user,
        )

    def restore(self, trashed_item: Page, trash_entry: TrashEntry):
        """
        Another page may have taken the name or the path in the meantime, in which
        case the restored page gets the next free one.
        """

        handler = PageHandler()
        builder = trashed_item.builder
        name = handler.find_unused_page_name(builder, trashed_item.name)
        path = handler.find_unused_page_path_for_restore(builder, trashed_item.path)
        if name != trashed_item.name or path != trashed_item.path:
            trashed_item.name = name
            trashed_item.path = path
            trashed_item.save(update_fields=["name", "path"])

        super().restore(trashed_item, trash_entry)

        BuilderHandler().invalidate_builder_public_properties_cache(builder)
        page_created.send(self, page=trashed_item, user=None)

    def permanently_delete_item(self, trashed_item: Page, trash_item_lookup_cache=None):
        trashed_item.delete()

    def get_restore_operation_type(self) -> str:
        return RestorePageOperationType.type
