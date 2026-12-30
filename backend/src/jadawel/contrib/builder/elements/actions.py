from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from jadawel.contrib.builder.action_scopes import (
    ELEMENT_ACTION_CONTEXT,
    page_action_scope,
)
from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.elements.registries import ElementType
from jadawel.contrib.builder.elements.service import ElementService
from jadawel.contrib.builder.elements.trash_types import ElementTrashableItemType
from jadawel.contrib.builder.elements.types import (
    ElementForUpdate,
    ElementsAndWorkflowActions,
)
from jadawel.contrib.builder.elements.undo import ElementUndoHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.workflow_actions.trash_types import (
    BuilderWorkflowActionTrashableItemType,
)
from jadawel.core.action.models import Action
from jadawel.core.action.registries import (
    ActionScopeStr,
    ActionTypeDescription,
    UndoableActionType,
)
from jadawel.core.exceptions import TrashItemDoesNotExist
from jadawel.core.trash.handler import TrashHandler


class ElementActionType(UndoableActionType):
    """
    The base of the actions on an element. They are undone from the page of the element,
    or from any page of the application if the element is on the shared page.
    """

    @classmethod
    def scope(cls, page: Page) -> ActionScopeStr:
        return page_action_scope(page)

    @classmethod
    def trash_element(cls, user: AbstractUser, element_id: int):
        element = ElementHandler().get_element_for_update(element_id)
        ElementService().delete_element(user, element)

    @classmethod
    def restore_element(cls, user: AbstractUser, element_id: int):
        TrashHandler.restore_item(user, ElementTrashableItemType.type, element_id)


class CreateElementActionType(ElementActionType):
    type = "create_element"
    analytics_params = ["builder_id", "page_id", "element_id", "element_type"]
    description = ActionTypeDescription(
        _("Create element"),
        _("Element (%(element_id)s) created"),
        ELEMENT_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        element_id: int
        element_type: str

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        element_type: ElementType,
        page: Page,
        before: Optional[Element] = None,
        **kwargs,
    ) -> Element:
        element = ElementService().create_element(
            user, element_type, page, before=before, **kwargs
        )

        builder = page.builder
        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id, builder.name, page.id, element.id, element_type.type
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return element

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.trash_element(user, params.element_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.restore_element(user, params.element_id)


class UpdateElementActionType(ElementActionType):
    type = "update_element"
    # Sent for every change made in the property panel, which would drown the other
    # builder events.
    capture_analytics_event = False
    description = ActionTypeDescription(
        _("Update element"),
        _("Element (%(element_id)s) updated"),
        ELEMENT_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        element_id: int
        element_type: str
        element_original_params: Dict[str, Any]
        element_new_params: Dict[str, Any]
        # Where the children of the columns that the update removed were.
        original_children_places: Dict[str, List[str]] = field(default_factory=dict)
        # The click actions that went to the trash with the columns or menu items the
        # update, or its last redo, removed. Undo restores them.
        trashed_workflow_action_ids: List[int] = field(default_factory=list)
        # The same for the last undo. Redo restores them.
        undo_trashed_workflow_action_ids: List[int] = field(default_factory=list)

    @classmethod
    def do(cls, user: AbstractUser, element: ElementForUpdate, **kwargs) -> Element:
        undo_handler = ElementUndoHandler()
        values_before = undo_handler.export_values(element)
        places_before = undo_handler.get_children_places(element)
        workflow_action_ids = undo_handler.get_workflow_action_ids(element)

        element = ElementService().update_element(user, element, **kwargs)

        original_values, new_values = undo_handler.get_changed_values(
            values_before, undo_handler.export_values(element)
        )
        if not new_values:
            return element

        places_after = undo_handler.get_children_places(element)
        page = element.page
        builder = page.builder
        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                page.id,
                element.id,
                element.get_type().type,
                original_values,
                new_values,
                {
                    child_id: place
                    for child_id, place in places_before.items()
                    if place != places_after.get(child_id)
                },
                cls._get_trashed_ids(undo_handler, element, workflow_action_ids),
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return element

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        element, trashed_ids = cls._replay(
            user,
            params.element_id,
            params.element_original_params,
            params.element_new_params,
        )
        ElementUndoHandler().restore_children_places(
            element, params.original_children_places
        )
        cls._restore_workflow_actions(user, params.trashed_workflow_action_ids)
        action_to_undo.params["undo_trashed_workflow_action_ids"] = trashed_ids

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        _element, trashed_ids = cls._replay(
            user,
            params.element_id,
            params.element_new_params,
            params.element_original_params,
        )
        cls._restore_workflow_actions(user, params.undo_trashed_workflow_action_ids)
        action_to_redo.params["trashed_workflow_action_ids"] = trashed_ids

    @classmethod
    def _get_trashed_ids(
        cls,
        undo_handler: ElementUndoHandler,
        element: Element,
        ids_before: List[int],
    ) -> List[int]:
        ids_after = set(undo_handler.get_workflow_action_ids(element))
        return [id for id in ids_before if id not in ids_after]

    @classmethod
    def _replay(
        cls,
        user: AbstractUser,
        element_id: int,
        values: Dict[str, Any],
        expected: Dict[str, Any],
    ):
        undo_handler = ElementUndoHandler()
        element = ElementHandler().get_element_for_update(element_id)
        undo_handler.check_lists_unchanged(element, expected)
        ids_before = undo_handler.get_workflow_action_ids(element)
        element = ElementService().update_element(
            user, element, **undo_handler.prepare_values(element, values)
        )
        return element, cls._get_trashed_ids(undo_handler, element, ids_before)

    @classmethod
    def _restore_workflow_actions(
        cls, user: AbstractUser, workflow_action_ids: List[int]
    ):
        for workflow_action_id in workflow_action_ids:
            try:
                TrashHandler.restore_item(
                    user,
                    BuilderWorkflowActionTrashableItemType.type,
                    workflow_action_id,
                )
            except TrashItemDoesNotExist:
                # The trash was emptied in the meantime.
                pass


class DeleteElementActionType(ElementActionType):
    type = "delete_element"
    analytics_params = ["builder_id", "page_id", "element_id", "element_type"]
    description = ActionTypeDescription(
        _("Delete element"),
        _("Element (%(element_id)s) deleted"),
        ELEMENT_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        element_id: int
        element_type: str

    @classmethod
    def do(cls, user: AbstractUser, element: ElementForUpdate) -> None:
        page = element.page
        builder = page.builder

        ElementService().delete_element(user, element)

        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                page.id,
                element.id,
                element.get_type().type,
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.restore_element(user, params.element_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.trash_element(user, params.element_id)


class DuplicateElementActionType(ElementActionType):
    type = "duplicate_element"
    analytics_params = ["builder_id", "page_id", "element_id", "element_type"]
    description = ActionTypeDescription(
        _("Duplicate element"),
        _("Element (%(element_id)s) duplicated"),
        ELEMENT_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        element_id: int
        element_type: str
        duplicated_element_id: int

    @classmethod
    def do(
        cls, user: AbstractUser, element: ElementForUpdate
    ) -> ElementsAndWorkflowActions:
        page = element.page
        builder = page.builder

        duplicated = ElementService().duplicate_element(user, element)

        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                page.id,
                element.id,
                element.get_type().type,
                # The copy comes first, followed by the copies of its children.
                duplicated["elements"][0].id,
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return duplicated

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.trash_element(user, params.duplicated_element_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.restore_element(user, params.duplicated_element_id)


class MoveElementActionType(ElementActionType):
    type = "move_element"
    analytics_params = ["builder_id", "page_id", "element_id", "element_type"]
    description = ActionTypeDescription(
        _("Move element"),
        _("Element (%(element_id)s) moved"),
        ELEMENT_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        # The page the element was moved from, where the move can be undone.
        page_id: int
        element_id: int
        element_type: str
        original_position: Dict[str, Any]
        new_position: Dict[str, Any]
        # The links to data sources that moving to the shared page dropped.
        original_data_source_links: Dict[str, Dict[str, Any]]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        target_page: Page,
        element: ElementForUpdate,
        parent_element: Optional[Element],
        place_in_container: str,
        before: Optional[Element] = None,
    ) -> Element:
        undo_handler = ElementUndoHandler()
        source_page = element.page
        original_position = undo_handler.get_position(element)
        data_source_links = undo_handler.get_data_source_links(element, target_page)

        element = ElementService().move_element(
            user,
            target_page,
            element,
            parent_element,
            place_in_container,
            before=before,
        )

        builder = source_page.builder
        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                source_page.id,
                element.id,
                element.get_type().type,
                original_position,
                undo_handler.get_position(element),
                data_source_links,
            ),
            scope=cls.scope(source_page),
            workspace=builder.workspace,
        )
        return element

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(user, params.element_id, params.original_position)
        ElementUndoHandler().restore_data_source_links(
            user, params.original_data_source_links
        )

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(user, params.element_id, params.new_position)

    @classmethod
    def _replay(cls, user: AbstractUser, element_id: int, position: Dict[str, Any]):
        element = ElementHandler().get_element_for_update(element_id)
        ElementUndoHandler().move_to_position(user, element, position)
