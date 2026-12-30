from dataclasses import dataclass
from typing import Any, Dict, Optional

from django.contrib.auth.models import AbstractUser
from django.utils.translation import gettext_lazy as _

from jadawel.contrib.builder.action_scopes import page_action_scope
from jadawel.contrib.builder.data_sources.handler import DataSourceHandler
from jadawel.contrib.builder.data_sources.models import DataSource
from jadawel.contrib.builder.data_sources.service import DataSourceService
from jadawel.contrib.builder.data_sources.trash_types import (
    DataSourceTrashableItemType,
)
from jadawel.contrib.builder.data_sources.types import DataSourceForUpdate
from jadawel.contrib.builder.pages.handler import PageHandler
from jadawel.contrib.builder.pages.models import Page
from jadawel.core.action.exceptions import ValuesChangedSinceAction
from jadawel.core.action.models import Action
from jadawel.core.action.registries import (
    ActionScopeStr,
    ActionTypeDescription,
    UndoableActionType,
)
from jadawel.core.services.models import Service
from jadawel.core.services.registries import ServiceType, service_type_registry
from jadawel.core.services.undo import ServiceUndoHandler
from jadawel.core.trash.handler import TrashHandler

DATA_SOURCE_ACTION_CONTEXT = _(
    'on page (%(page_id)s) in builder "%(builder_name)s" (%(builder_id)s).'
)


class DataSourceActionType(UndoableActionType):
    """
    The base of the actions on a data source. They are undone from the page of the data
    source, or from any page of the application if every page can use it.
    """

    @classmethod
    def scope(cls, page: Page) -> ActionScopeStr:
        return page_action_scope(page)

    @classmethod
    def trash_data_source(cls, user: AbstractUser, data_source_id: int):
        data_source = DataSourceHandler().get_data_source_for_update(data_source_id)
        DataSourceService().delete_data_source(user, data_source)

    @classmethod
    def restore_data_source(cls, user: AbstractUser, data_source_id: int):
        TrashHandler.restore_item(
            user, DataSourceTrashableItemType.type, data_source_id
        )


class CreateDataSourceActionType(DataSourceActionType):
    type = "create_data_source"
    analytics_params = ["builder_id", "page_id", "data_source_id"]
    description = ActionTypeDescription(
        _("Create data source"),
        _('Data source "%(data_source_name)s" (%(data_source_id)s) created'),
        DATA_SOURCE_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        data_source_id: int
        data_source_name: str

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        page: Page,
        service_type: Optional[ServiceType] = None,
        name: Optional[str] = None,
        before: Optional[DataSource] = None,
        **kwargs,
    ) -> DataSource:
        data_source = DataSourceService().create_data_source(
            user, page, service_type=service_type, name=name, before=before, **kwargs
        )

        builder = page.builder
        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id, builder.name, page.id, data_source.id, data_source.name
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )
        return data_source

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.trash_data_source(user, params.data_source_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.restore_data_source(user, params.data_source_id)


class UpdateDataSourceActionType(DataSourceActionType):
    type = "update_data_source"
    # Sent for every change made in the form, which would drown the other builder
    # events.
    capture_analytics_event = False
    description = ActionTypeDescription(
        _("Update data source"),
        _('Data source "%(data_source_name)s" (%(data_source_id)s) updated'),
        DATA_SOURCE_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        # The page the data source was on, where the change can be undone.
        page_id: int
        data_source_id: int
        data_source_name: str
        # What changed: `name`, `page_id` with `order`, `service_type`, and `service`
        # for the configuration of the service. The sensitive values are encrypted.
        original_values: Dict[str, Any]
        new_values: Dict[str, Any]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        data_source: DataSourceForUpdate,
        service_type: Optional[ServiceType] = None,
        **kwargs,
    ) -> DataSource:
        page = data_source.page
        builder = page.builder
        before = cls._export(data_source)

        data_source = DataSourceService().update_data_source(
            user, data_source, service_type=service_type, **kwargs
        )

        original_values, new_values = cls._get_changes(before, cls._export(data_source))
        if new_values:
            cls.register_action(
                user=user,
                params=cls.Params(
                    builder.id,
                    builder.name,
                    page.id,
                    data_source.id,
                    data_source.name,
                    original_values,
                    new_values,
                ),
                scope=cls.scope(page),
                workspace=builder.workspace,
            )
        return data_source

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(
            user, params.data_source_id, params.original_values, params.new_values
        )

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(
            user, params.data_source_id, params.new_values, params.original_values
        )

    @classmethod
    def _export(cls, data_source: DataSource) -> Dict[str, Any]:
        service = data_source.service
        return {
            "name": data_source.name,
            "page_id": data_source.page_id,
            "order": str(data_source.order),
            "service_type": service.specific.get_type().type if service else None,
            "service": ServiceUndoHandler().export_values(service) if service else {},
        }

    @classmethod
    def _get_changes(cls, before: Dict[str, Any], after: Dict[str, Any]):
        undo_handler = ServiceUndoHandler()
        original, new = undo_handler.get_changed_values(before, after)

        if "page_id" in new:
            # The number can be the same on both pages, but still belongs to the move.
            original["order"], new["order"] = before["order"], after["order"]

        if "service_type" not in new and "service" in new:
            original["service"], new["service"] = undo_handler.get_changed_values(
                before["service"], after["service"]
            )

        for values, exported in ((original, before), (new, after)):
            if values.get("service"):
                values["service"] = undo_handler.seal(
                    service_type_registry.get(exported["service_type"]),
                    values["service"],
                )
        return original, new

    @classmethod
    def _replay(
        cls,
        user: AbstractUser,
        data_source_id: int,
        values: Dict[str, Any],
        expected: Dict[str, Any],
    ):
        handler = DataSourceHandler()
        data_source = handler.get_data_source_for_update(data_source_id)
        service = data_source.service.specific if data_source.service_id else None
        current_type = service.get_type() if service else None
        cls._check_service_unchanged(service, expected)

        kwargs = {}
        page = data_source.page
        if "page_id" in values:
            page = PageHandler().get_page(
                values["page_id"],
                base_queryset=Page.objects.filter(builder_id=page.builder_id),
            )
            kwargs["page"] = page
        if "name" in values:
            kwargs["name"] = cls._get_free_name(data_source, page, values["name"])

        service_type = current_type
        if "service_type" in values:
            type_name = values["service_type"]
            service_type = service_type_registry.get(type_name) if type_name else None
            kwargs["new_service_type"] = service_type

        relations = {}
        if service_type and values.get("service"):
            undo_handler = ServiceUndoHandler()
            service_values, relations = undo_handler.split_relations(
                service_type, undo_handler.unseal(service_type, values["service"])
            )
            kwargs.update(service_values)

        data_source = DataSourceService().update_data_source(
            user, data_source, service_type=current_type, **kwargs
        )
        # The other clients are told once the transaction is over, so they receive the
        # changes below as well.
        data_source.service = ServiceUndoHandler().apply_relations(
            data_source.service, relations
        )
        if "page_id" in values:
            cls._put_back_order(user, data_source, values["order"])

    @classmethod
    def _check_service_unchanged(
        cls, service: Optional[Service], expected: Dict[str, Any]
    ):
        type_name = service.get_type().type if service else None
        if "service_type" in expected and expected["service_type"] != type_name:
            raise ValuesChangedSinceAction()
        ServiceUndoHandler().check_relations_unchanged(service, expected.get("service"))

    @classmethod
    def _put_back_order(cls, user: AbstractUser, data_source: DataSource, order: str):
        # The trashed ones count, so that they can be restored at their own place.
        others = DataSource.objects_and_trash.filter(page_id=data_source.page_id)
        taken_by = others.exclude(id=data_source.id).filter(order=order).first()
        if taken_by:
            DataSourceService().move_data_source(user, data_source, before=taken_by)
            return

        data_source.order = order
        data_source.save(update_fields=["order"])
        data_source.refresh_from_db(fields=["order"])

    @classmethod
    def _get_free_name(cls, data_source: DataSource, page: Page, name: str) -> str:
        others = DataSource.objects.filter(page=page, name=name)
        if others.exclude(id=data_source.id).exists():
            return DataSourceHandler().find_unused_data_source_name(page, name)
        return name


class DeleteDataSourceActionType(DataSourceActionType):
    type = "delete_data_source"
    analytics_params = ["builder_id", "page_id", "data_source_id"]
    description = ActionTypeDescription(
        _("Delete data source"),
        _('Data source "%(data_source_name)s" (%(data_source_id)s) deleted'),
        DATA_SOURCE_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        data_source_id: int
        data_source_name: str

    @classmethod
    def do(cls, user: AbstractUser, data_source: DataSourceForUpdate) -> None:
        page = data_source.page
        builder = page.builder

        DataSourceService().delete_data_source(user, data_source)

        cls.register_action(
            user=user,
            params=cls.Params(
                builder.id, builder.name, page.id, data_source.id, data_source.name
            ),
            scope=cls.scope(page),
            workspace=builder.workspace,
        )

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls.restore_data_source(user, params.data_source_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls.trash_data_source(user, params.data_source_id)


class MoveDataSourceActionType(DataSourceActionType):
    type = "move_data_source"
    analytics_params = ["builder_id", "page_id", "data_source_id"]
    description = ActionTypeDescription(
        _("Move data source"),
        _('Data source "%(data_source_name)s" (%(data_source_id)s) moved'),
        DATA_SOURCE_ACTION_CONTEXT,
    )

    @dataclass
    class Params:
        builder_id: int
        builder_name: str
        page_id: int
        data_source_id: int
        data_source_name: str
        # The data source that followed, or none if it was the last one.
        original_before_id: Optional[int]
        new_before_id: Optional[int]

    @classmethod
    def do(
        cls,
        user: AbstractUser,
        data_source: DataSourceForUpdate,
        before: Optional[DataSource] = None,
    ) -> DataSource:
        page = data_source.page
        builder = page.builder
        original_before_id = cls._get_next_id(data_source)

        data_source = DataSourceService().move_data_source(
            user, data_source, before=before
        )

        new_before_id = cls._get_next_id(data_source)
        if new_before_id != original_before_id:
            cls.register_action(
                user=user,
                params=cls.Params(
                    builder.id,
                    builder.name,
                    page.id,
                    data_source.id,
                    data_source.name,
                    original_before_id,
                    new_before_id,
                ),
                scope=cls.scope(page),
                workspace=builder.workspace,
            )
        return data_source

    @classmethod
    def undo(cls, user: AbstractUser, params: Params, action_to_undo: Action):
        cls._replay(user, params.data_source_id, params.original_before_id)

    @classmethod
    def redo(cls, user: AbstractUser, params: Params, action_to_redo: Action):
        cls._replay(user, params.data_source_id, params.new_before_id)

    @classmethod
    def _get_next_id(cls, data_source: DataSource) -> Optional[int]:
        ids = list(
            DataSource.objects.filter(page_id=data_source.page_id).values_list(
                "id", flat=True
            )
        )
        following = ids[ids.index(data_source.id) + 1 :]
        return following[0] if following else None

    @classmethod
    def _replay(cls, user: AbstractUser, data_source_id: int, before_id: Optional[int]):
        data_source = DataSourceHandler().get_data_source_for_update(data_source_id)
        # It goes to the end if the one that followed is gone.
        before = DataSource.objects.filter(
            id=before_id, page_id=data_source.page_id
        ).first()
        DataSourceService().move_data_source(user, data_source, before=before)
