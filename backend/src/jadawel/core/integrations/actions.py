import dataclasses
from typing import Any, Dict, Optional

from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from jadawel.core.action.models import Action
from jadawel.core.action.registries import (
    ActionScopeStr,
    ActionTypeDescription,
    UndoableActionType,
)
from jadawel.core.action.scopes import ApplicationActionScopeType
from jadawel.core.integrations.handler import IntegrationHandler
from jadawel.core.integrations.models import Integration
from jadawel.core.integrations.registries import IntegrationType
from jadawel.core.integrations.service import IntegrationService
from jadawel.core.integrations.trash_types import IntegrationTrashableItemType
from jadawel.core.integrations.types import IntegrationForUpdate
from jadawel.core.models import Application
from jadawel.core.trash.handler import TrashHandler

INTEGRATION_ACTION_CONTEXT = _(
    'in application "%(application_name)s" (%(application_id)s).'
)


class IntegrationActionType(UndoableActionType):
    """
    The base of the actions on an integration, undone from its application.
    """

    analytics_params = ["application_id", "integration_id", "integration_type"]

    @dataclasses.dataclass
    class Params:
        application_id: int
        application_name: str
        integration_id: int
        integration_name: str
        integration_type: str

    @classmethod
    def scope(cls, application_id: int) -> ActionScopeStr:
        return ApplicationActionScopeType.value(application_id)

    @classmethod
    def _get_params(cls, integration: Integration, *args) -> "Params":
        application = integration.application
        return cls.Params(
            application.id,
            application.name,
            integration.id,
            integration.name,
            integration.get_type().type,
            *args,
        )

    @classmethod
    def _register(cls, user: AbstractUser, integration: Integration, params: "Params"):
        cls.register_action(
            user=user,
            params=params,
            scope=cls.scope(integration.application_id),
            workspace=integration.application.workspace,
        )

    @classmethod
    def trash_integration(cls, user: AbstractUser, integration_id: int):
        integration = IntegrationHandler().get_integration_for_update(integration_id)
        IntegrationService().delete_integration(user, integration)

    @classmethod
    def restore_integration(cls, user: AbstractUser, integration_id: int):
        TrashHandler.restore_item(
            user, IntegrationTrashableItemType.type, integration_id
        )


class CreateIntegrationActionType(IntegrationActionType):
    type = "create_integration"
    description = ActionTypeDescription(
        _("Create integration"),
        _('Integration "%(integration_name)s" (%(integration_id)s) created'),
        INTEGRATION_ACTION_CONTEXT,
    )

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        integration_type: IntegrationType,
        application: Application,
        before: Optional[Integration] = None,
        **kwargs,
    ) -> Integration:
        integration = IntegrationService().create_integration(
            user, integration_type, application, before=before, **kwargs
        )
        cls._register(user, integration, cls._get_params(integration))
        return integration

    @classmethod
    def undo(cls, user: AbstractUser, params: Any, action_to_undo: Action):
        cls.trash_integration(user, params.integration_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Any, action_to_redo: Action):
        cls.restore_integration(user, params.integration_id)


class UpdateIntegrationActionType(IntegrationActionType):
    """
    The connection settings of an integration say who or what it signs in with, and the
    API never gives the secrets back. So neither goes into the action log: a change to
    them is logged by name only, and can't be undone.
    """

    type = "update_integration"
    description = ActionTypeDescription(
        _("Update integration"),
        _('Integration "%(integration_name)s" (%(integration_id)s) updated'),
        INTEGRATION_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params(IntegrationActionType.Params):
        original_values: Dict[str, Any]
        new_values: Dict[str, Any]

    @classmethod
    def do(
        cls, user: AbstractUser, integration: IntegrationForUpdate, **kwargs
    ) -> Integration:
        names = ["name", *integration.get_type().allowed_fields]
        before = {name: getattr(integration, name) for name in names}

        integration = IntegrationService().update_integration(
            user, integration, **kwargs
        )

        changed = [name for name in names if before[name] != getattr(integration, name)]
        excluded = integration.get_type().get_action_log_excluded_fields()
        undoable = [name for name in changed if name not in excluded]
        params = cls._get_params(
            integration,
            {name: before[name] for name in undoable},
            {name: getattr(integration, name) for name in undoable},
        )

        if undoable:
            cls._register(user, integration, params)
        elif changed:
            cls.send_action_done_signal(
                user,
                dataclasses.asdict(params),
                cls.scope(integration.application_id),
                integration.application.workspace,
            )
        return integration

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(user, params.integration_id, params.original_values)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(user, params.integration_id, params.new_values)

    @classmethod
    def _replay(cls, user: AbstractUser, integration_id: int, values: Dict[str, Any]):
        integration = IntegrationHandler().get_integration_for_update(integration_id)
        IntegrationService().put_back_values(user, integration, values)


class DeleteIntegrationActionType(IntegrationActionType):
    type = "delete_integration"
    description = ActionTypeDescription(
        _("Delete integration"),
        _('Integration "%(integration_name)s" (%(integration_id)s) deleted'),
        INTEGRATION_ACTION_CONTEXT,
    )

    @classmethod
    def do(cls, user: AbstractUser, integration: IntegrationForUpdate) -> None:
        params = cls._get_params(integration)
        IntegrationService().delete_integration(user, integration)
        cls._register(user, integration, params)

    @classmethod
    def undo(cls, user: AbstractUser, params: Any, action_to_undo: Action):
        cls.restore_integration(user, params.integration_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Any, action_to_redo: Action):
        cls.trash_integration(user, params.integration_id)


class MoveIntegrationActionType(IntegrationActionType):
    type = "move_integration"
    description = ActionTypeDescription(
        _("Move integration"),
        _('Integration "%(integration_name)s" (%(integration_id)s) moved'),
        INTEGRATION_ACTION_CONTEXT,
    )

    @dataclasses.dataclass
    class Params(IntegrationActionType.Params):
        # The integration that followed, or none if it was the last one.
        original_before_id: Optional[int]
        new_before_id: Optional[int]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        integration: IntegrationForUpdate,
        before: Optional[Integration] = None,
    ) -> Integration:
        original_before_id = cls._get_next_id(integration)
        integration = IntegrationService().move_integration(user, integration, before)
        new_before_id = cls._get_next_id(integration)

        if new_before_id != original_before_id:
            cls._register(
                user,
                integration,
                cls._get_params(integration, original_before_id, new_before_id),
            )
        return integration

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(user, params.integration_id, params.original_before_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(user, params.integration_id, params.new_before_id)

    @classmethod
    def _get_next_id(cls, integration: Integration) -> Optional[int]:
        ids = list(
            Integration.objects.filter(
                application_id=integration.application_id
            ).values_list("id", flat=True)
        )
        following = ids[ids.index(integration.id) + 1 :]
        return following[0] if following else None

    @classmethod
    def _replay(cls, user: AbstractUser, integration_id: int, before_id: Optional[int]):
        integration = IntegrationHandler().get_integration_for_update(integration_id)
        # It goes to the end if the one that followed is gone.
        before = Integration.objects.filter(
            id=before_id, application_id=integration.application_id
        ).first()
        IntegrationService().move_integration(user, integration, before)
