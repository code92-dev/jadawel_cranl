from typing import Any, Dict, Optional

from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.contrib.builder.workflow_actions.operations import (
    RestoreBuilderWorkflowActionOperationType,
)
from jadawel.contrib.builder.workflow_actions.signals import (
    workflow_action_created,
    workflow_action_deleted,
)
from jadawel.core.models import TrashEntry
from jadawel.core.trash.exceptions import TrashItemRestorationDisallowed
from jadawel.core.trash.registries import TrashableItemType, TrashOperationType


class ReplaceBuilderWorkflowActionTrashOperationType(TrashOperationType):
    """
    Used when the type of a workflow action changes. The action is replaced by a new
    one, and the old one is kept so that the change can be undone. The caller tells the
    other clients about the swap.
    """

    type = "replace_builder_workflow_action"
    managed = True
    send_post_trash_deleted_signal = False
    send_post_restore_created_signal = False


class RemoveBuilderWorkflowActionEventTrashOperationType(TrashOperationType):
    """
    Used when the column or menu item that starts a workflow action is removed from its
    element. Only undoing that change can bring the action back, because it needs the
    column or menu item.
    """

    type = "remove_builder_workflow_action_event"
    managed = True


class BuilderWorkflowActionTrashableItemType(TrashableItemType):
    type = "builder_workflow_action"
    model_class = BuilderWorkflowAction

    def get_parent(self, trashed_item: BuilderWorkflowAction) -> Optional[Any]:
        return trashed_item.element or trashed_item.page

    def get_name(self, trashed_item: BuilderWorkflowAction) -> str:
        return f"{trashed_item.get_type().type} ({trashed_item.id})"

    def trash(
        self,
        item_to_trash: BuilderWorkflowAction,
        requesting_user,
        trash_entry: TrashEntry,
    ):
        super().trash(item_to_trash, requesting_user, trash_entry)

        if trash_entry.get_operation_type().send_post_trash_deleted_signal:
            workflow_action_deleted.send(
                self,
                workflow_action_id=item_to_trash.id,
                page=item_to_trash.page,
                user=requesting_user,
            )

    def restore(self, trashed_item: BuilderWorkflowAction, trash_entry: TrashEntry):
        uid = BuilderWorkflowAction.get_event_uid(trashed_item.event)
        if uid is not None:
            element = trashed_item.element and trashed_item.element.specific
            if element is None or uid not in element.get_type().get_event_uids(element):
                raise TrashItemRestorationDisallowed(
                    "This workflow action cannot be restored because the column or "
                    "menu item that starts it has been removed."
                )

        super().restore(trashed_item, trash_entry)

        if trash_entry.get_operation_type().send_post_restore_created_signal:
            workflow_action_created.send(
                self, workflow_action=trashed_item.specific, user=None
            )

    def permanently_delete_item(
        self,
        trashed_item: BuilderWorkflowAction,
        trash_item_lookup_cache: Dict[str, Any] = None,
    ):
        trashed_item.delete()

    def get_restore_operation_type(self) -> str:
        return RestoreBuilderWorkflowActionOperationType.type
