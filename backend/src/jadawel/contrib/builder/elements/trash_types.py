from typing import Any, Dict, List, Union

from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.elements.operations import RestoreElementOperationType
from jadawel.contrib.builder.elements.signals import element_deleted, elements_created
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.workflow_actions.handler import (
    BuilderWorkflowActionHandler,
)
from jadawel.contrib.builder.workflow_actions.models import BuilderWorkflowAction
from jadawel.core.models import TrashEntry
from jadawel.core.trash.registries import TrashableItemType


class ElementTrashableItemType(TrashableItemType):
    """
    An element goes to the trash together with everything inside it. The ids of its
    descendants are stored on the trash entry, so that restoring it doesn't bring back
    a child that had been deleted before.
    """

    type = "builder_element"
    model_class = Element

    def get_parent(self, trashed_item: Element) -> Union[Element, Page]:
        return trashed_item.parent_element or trashed_item.page

    def get_name(self, trashed_item: Element) -> str:
        return f"{trashed_item.get_type().type} ({trashed_item.id})"

    def get_additional_restoration_data(self, trashed_item: Element) -> Dict[str, Any]:
        return {
            "descendant_ids": ElementHandler().get_descendant_ids(trashed_item),
        }

    def trash(self, item_to_trash: Element, requesting_user, trash_entry: TrashEntry):
        descendant_ids = trash_entry.additional_restoration_data["descendant_ids"]

        super().trash(item_to_trash, requesting_user, trash_entry)
        Element.objects_and_trash.filter(id__in=descendant_ids).update(trashed=True)

        ElementHandler().clear_page_elements_cache(item_to_trash.page)
        element_deleted.send(
            self,
            element_id=item_to_trash.id,
            page=item_to_trash.page,
            user=requesting_user,
            descendant_ids=descendant_ids,
        )

    def restore(self, trashed_item: Element, trash_entry: TrashEntry):
        handler = ElementHandler()
        page = trashed_item.page
        descendant_ids = trash_entry.additional_restoration_data["descendant_ids"]

        super().restore(trashed_item, trash_entry)
        Element.objects_and_trash.filter(id__in=descendant_ids).update(trashed=False)

        handler.clear_page_elements_cache(page)
        handler.ensure_place_in_container_exists(trashed_item)

        elements = self._get_elements(page, [trashed_item.id, *descendant_ids])
        workflow_actions = BuilderWorkflowActionHandler().get_workflow_actions(
            page,
            base_queryset=BuilderWorkflowAction.objects.filter(
                element_id__in=[element.id for element in elements]
            ),
        )
        elements_created.send(
            self,
            elements=elements,
            page=page,
            user=None,
            workflow_actions=list(workflow_actions),
        )

    def _get_elements(self, page: Page, element_ids: List[int]) -> List[Element]:
        """
        Returns the specific elements in the order of the ids, parents first.
        """

        elements = {
            element.id: element
            for element in ElementHandler().get_elements(
                page, base_queryset=Element.objects.filter(id__in=element_ids)
            )
        }
        return [elements[id] for id in element_ids if id in elements]

    def permanently_delete_item(
        self, trashed_item: Element, trash_item_lookup_cache=None
    ):
        """
        Cleans up what the element and its descendants own, like the columns of a table
        and the items of a menu, which a restore would have needed.
        """

        descendant_ids = ElementHandler().get_descendant_ids(
            trashed_item, include_trash=True
        )
        for descendant in Element.objects_and_trash.filter(id__in=descendant_ids):
            descendant.get_type().before_delete(descendant.specific)

        ElementHandler().delete_element(trashed_item.specific)

    def get_restore_operation_type(self) -> str:
        return RestoreElementOperationType.type
