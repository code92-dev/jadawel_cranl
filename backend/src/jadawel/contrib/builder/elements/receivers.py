from django.db.models import F, Func, Value

from jadawel.contrib.builder.elements.collection_field_types import (
    LinkCollectionFieldType,
)
from jadawel.contrib.builder.elements.models import CollectionField
from jadawel.core.trash.signals import permanently_deleted


def page_deleted_update_link_collection_fields(sender, trash_item_id: int, **kwargs):
    """
    When a page is permanently deleted, find all `CollectionField` of `type=link`
    that point to it and reset their `navigate_to_page_id` to `None`. A page in the
    trash keeps the links to it, so that restoring the page brings them back.
    """

    from jadawel.contrib.builder.pages.trash_types import PageTrashableItemType

    if sender != PageTrashableItemType.type:
        return

    CollectionField.objects.filter(type=LinkCollectionFieldType.type).filter(
        config__navigate_to_page_id=trash_item_id
    ).update(
        config=Func(
            F("config"),
            Value(["navigate_to_page_id"]),
            Value("null"),
            function="jsonb_set",
        )
    )


def connect_link_collection_field_type_to_page_delete_signal():
    """
    When LinkCollectionFieldType is registered, this is called so that the permanently_deleted
    signal is connected to the `page_deleted_update_link_collection_fields` receiver.
    This is so that we only execute the handler if the LinkCollectionFieldType is used.
    """

    permanently_deleted.connect(page_deleted_update_link_collection_fields)


def disconnect_link_collection_field_type_from_page_delete_signal():
    """
    The opposite of `connect_link_collection_field_type_to_page_delete_signal`, this
    will disconnect the `permanently_deleted` signal from the receiver.
    """

    permanently_deleted.disconnect(page_deleted_update_link_collection_fields)
