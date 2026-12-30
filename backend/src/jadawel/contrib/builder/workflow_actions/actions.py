import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import FieldDoesNotExist
from django.db.models import ForeignKey
from django.utils.translation import gettext_lazy as _

from jadawel.contrib.builder.action_scopes import page_action_scope
from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.elements.handler import ElementHandler
from jadawel.contrib.builder.elements.models import Element
from jadawel.contrib.builder.pages.handler import PageHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.contrib.builder.workflow_actions.handler import (
    BuilderWorkflowActionHandler,
)
from jadawel.contrib.builder.workflow_actions.models import (
    BuilderWorkflowAction,
    BuilderWorkflowServiceAction,
)
from jadawel.contrib.builder.workflow_actions.service import (
    BuilderWorkflowActionService,
)
from jadawel.contrib.builder.workflow_actions.trash_types import (
    BuilderWorkflowActionTrashableItemType,
)
from jadawel.contrib.builder.workflow_actions.workflow_action_types import (
    BuilderWorkflowActionType,
)
from jadawel.core.action.models import Action
from jadawel.core.action.registries import (
    ActionScopeStr,
    ActionTypeDescription,
    UndoableActionType,
)
from jadawel.core.encoders import JSONEncoderSupportingDataClasses
from jadawel.core.services.undo import ServiceUndoHandler
from jadawel.core.trash.handler import TrashHandler
from jadawel.core.workflow_actions.models import WorkflowAction

WORKFLOW_ACTION_ACTION_CONTEXT = _(
    'of type "%(workflow_action_type)s" on page (%(page_id)s) in builder '
    '"%(builder_name)s" (%(builder_id)s).'
)

# Where a workflow action belongs, which its form doesn't change.
PLACE_FIELDS = ("order", "page", "page_id", "element", "element_id")


class BuilderWorkflowActionActionType(UndoableActionType):
    """
    The base of the actions on what happens after a click or another event. They are
    undone from the page, or from any page of the application if the element is on the
    shared page.
    """

    @classmethod
    def scope(cls, page: Page) -> ActionScopeStr:
        return page_action_scope(page)

    @classmethod
    def trash_workflow_action(cls, user: AbstractUser, workflow_action_id: int):
        workflow_action = BuilderWorkflowActionHandler().get_workflow_action(
            workflow_action_id
        )
        BuilderWorkflowActionService().delete_workflow_action(user, workflow_action)

    @classmethod
    def restore_workflow_action(cls, user: AbstractUser, workflow_action_id: int):
        TrashHandler.restore_item(
            user, BuilderWorkflowActionTrashableItemType.type, workflow_action_id
        )


class CreateBuilderWorkflowActionActionType(BuilderWorkflowActionActionType):
    type = "create_builder_workflow_action"
    analytics_params = ["builder_id", "page_id", "workflow_action_type"]
    description = ActionTypeDescription(
        _("Create workflow action"),
        _("Workflow action (%(workflow_action_id)s) created"),
        WORKFLOW_ACTION_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        workflow_action_id: int
        workflow_action_type: str

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        workflow_action_type: BuilderWorkflowActionType,
        page: Page,
        **kwargs,
    ) -> WorkflowAction:
        workflow_action = BuilderWorkflowActionService().create_workflow_action(
            user, workflow_action_type, page, **kwargs
        )

        builder = page.builder
        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                page.id,
                workflow_action.id,
                workflow_action_type.type,
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return workflow_action

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.trash_workflow_action(user, params.workflow_action_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.restore_workflow_action(user, params.workflow_action_id)


class UpdateBuilderWorkflowActionActionType(BuilderWorkflowActionActionType):
    type = "update_builder_workflow_action"
    # Sent for every change made in the form, which would drown the other builder
    # events.
    capture_analytics_event = False
    description = ActionTypeDescription(
        _("Update workflow action"),
        _("Workflow action (%(workflow_action_id)s) updated"),
        WORKFLOW_ACTION_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        workflow_action_id: int
        workflow_action_type: str
        # What changed, with the configuration of the service under `service`. The
        # sensitive values are encrypted.
        original_values: Dict[str, Any] = field(default_factory=dict)
        new_values: Dict[str, Any] = field(default_factory=dict)
        # Set if the type changed. That creates another workflow action, and the
        # original one waits in the trash for an undo.
        original_workflow_action_id: Optional[int] = None

    @classmethod
    def do(
        cls, user: AbstractUser, workflow_action: WorkflowAction, **kwargs
    ) -> WorkflowAction:
        page = workflow_action.page
        builder = page.builder
        original_id = workflow_action.id
        before = cls._export(workflow_action)

        workflow_action = BuilderWorkflowActionService().update_workflow_action(
            user, workflow_action, **kwargs
        )

        params = cls.Params(
            builder.id,
            builder.name,
            page.id,
            workflow_action.id,
            workflow_action.get_type().type,
        )
        if workflow_action.id != original_id:
            params.original_workflow_action_id = original_id
        else:
            params.original_values, params.new_values = cls._get_changes(
                workflow_action, before, cls._export(workflow_action)
            )
            if not params.new_values:
                return workflow_action

        cls.register_action(
            user=user,
            params=params,
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return workflow_action

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        if params.original_workflow_action_id:
            cls._swap(
                user, params.workflow_action_id, params.original_workflow_action_id
            )
        else:
            cls._replay(
                user,
                params.workflow_action_id,
                params.original_values,
                params.new_values,
            )

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        if params.original_workflow_action_id:
            cls._swap(
                user, params.original_workflow_action_id, params.workflow_action_id
            )
        else:
            cls._replay(
                user,
                params.workflow_action_id,
                params.new_values,
                params.original_values,
            )

    @classmethod
    def _export(cls, workflow_action: WorkflowAction) -> Dict[str, Any]:
        values = {}
        for name in workflow_action.get_type().allowed_fields:
            if name in PLACE_FIELDS or name == "service":
                continue
            try:
                model_field = workflow_action._meta.get_field(name)
            except FieldDoesNotExist:
                continue
            key = model_field.attname if isinstance(model_field, ForeignKey) else name
            values[key] = getattr(workflow_action, key)

        values = json.loads(json.dumps(values, cls=JSONEncoderSupportingDataClasses))
        if isinstance(workflow_action, BuilderWorkflowServiceAction):
            values["service"] = ServiceUndoHandler().export_values(
                workflow_action.service
            )
        return values

    @classmethod
    def _get_changes(
        cls,
        workflow_action: WorkflowAction,
        before: Dict[str, Any],
        after: Dict[str, Any],
    ):
        undo_handler = ServiceUndoHandler()
        original, new = undo_handler.get_changed_values(before, after)
        if "service" in new:
            service_type = workflow_action.service.get_type()
            original["service"], new["service"] = [
                undo_handler.seal(service_type, values)
                for values in undo_handler.get_changed_values(
                    before["service"], after["service"]
                )
            ]
        return original, new

    @classmethod
    def _replay(
        cls,
        user: AbstractUser,
        workflow_action_id: int,
        values: Dict[str, Any],
        expected: Dict[str, Any],
    ):
        workflow_action = BuilderWorkflowActionHandler().get_workflow_action(
            workflow_action_id
        )
        values = PageHandler().without_links_to_missing_pages(
            workflow_action.page.builder, values
        )
        data_source_id = values.get("data_source_id")
        if (
            data_source_id
            and not DataSource.objects_and_trash.filter(id=data_source_id).exists()
        ):
            values["data_source_id"] = None

        undo_handler = ServiceUndoHandler()
        relations = {}
        if "service" in values:
            undo_handler.check_relations_unchanged(
                workflow_action.service, expected["service"]
            )
            service_type = workflow_action.service.get_type()
            values["service"], relations = undo_handler.split_relations(
                service_type, undo_handler.unseal(service_type, values["service"])
            )

        workflow_action = BuilderWorkflowActionService().update_workflow_action(
            user, workflow_action, **values
        )
        if relations:
            # The other clients are told once the transaction is over, so they receive
            # these as well.
            workflow_action.service = undo_handler.apply_relations(
                workflow_action.service, relations
            )

    @classmethod
    def _swap(cls, user: AbstractUser, current_id: int, previous_id: int):
        workflow_action = BuilderWorkflowActionHandler().get_workflow_action(current_id)
        BuilderWorkflowActionService().bring_back_replaced_workflow_action(
            user, workflow_action, previous_id
        )


class DeleteBuilderWorkflowActionActionType(BuilderWorkflowActionActionType):
    type = "delete_builder_workflow_action"
    analytics_params = ["builder_id", "page_id", "workflow_action_type"]
    description = ActionTypeDescription(
        _("Delete workflow action"),
        _("Workflow action (%(workflow_action_id)s) deleted"),
        WORKFLOW_ACTION_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        workflow_action_id: int
        workflow_action_type: str

    @classmethod
    def do(cls, user: AbstractUser, workflow_action: WorkflowAction) -> None:
        page = workflow_action.page
        builder = page.builder

        BuilderWorkflowActionService().delete_workflow_action(user, workflow_action)

        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id,
                builder.name,
                page.id,
                workflow_action.id,
                workflow_action.get_type().type,
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.restore_workflow_action(user, params.workflow_action_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.trash_workflow_action(user, params.workflow_action_id)


class OrderBuilderWorkflowActionsActionType(BuilderWorkflowActionActionType):
    type = "order_builder_workflow_actions"
    analytics_params = ["builder_id", "page_id", "element_id"]
    description = ActionTypeDescription(
        _("Order workflow actions"),
        _("Workflow actions of element (%(element_id)s) reordered"),
        _('on page (%(page_id)s) in builder "%(builder_name)s" (%(builder_id)s).'),
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        element_id: Optional[int]
        original_order: List[int]
        new_order: List[int]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        page: Page,
        order: List[int],
        element: Optional[Element] = None,
    ) -> List[int]:
        original_order = cls._get_order(page, element)

        full_order = BuilderWorkflowActionService().order_workflow_actions(
            user, page, order, element=element
        )

        new_order = cls._get_order(page, element)
        if new_order != original_order:
            builder = page.builder
            cls.register_action(
                user=user,
                params=cls.Params(
                    builder.id,
                    builder.name,
                    page.id,
                    element.id if element else None,
                    original_order,
                    new_order,
                ),
                scope=cls.scope(page),
                workspace=builder.workspace,
            )
        return full_order

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(user, params, params.original_order)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(user, params, params.new_order)

    @classmethod
    def _get_order(cls, page: Page, element: Optional[Element]) -> List[int]:
        return list(
            BuilderWorkflowAction.objects.filter(
                page=page, element=element
            ).values_list("id", flat=True)
        )

    @classmethod
    def _replay(cls, user: AbstractUser, params: Params, order: List[int]):
        page = PageHandler().get_page(params.page_id)
        element = (
            ElementHandler().get_element(params.element_id)
            if params.element_id
            else None
        )
        # Some can be gone by now, and new ones go last.
        existing_ids = cls._get_order(page, element)
        BuilderWorkflowActionService().order_workflow_actions(
            user,
            page,
            [id for id in order if id in existing_ids],
            element=element,
        )
