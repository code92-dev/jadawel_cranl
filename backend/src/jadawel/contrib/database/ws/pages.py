from typing import Optional

from django.conf import settings
from django.contrib.auth.models import AbstractUser

from jadawel.contrib.database.rows.exceptions import RowDoesNotExist
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.table.exceptions import TableDoesNotExist
from jadawel.contrib.database.table.handler import TableHandler
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.table.operations import (
    ListenToAllDatabaseTableEventsOperationType,
)
from jadawel.contrib.database.views.exceptions import (
    NoAuthorizationToPubliclySharedView,
    ViewDoesNotExist,
)
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.contrib.database.views.registries import view_type_registry
from jadawel.core.exceptions import PermissionException
from jadawel.core.handler import CoreHandler
from jadawel.core.registries import permission_manager_type_registry
from jadawel.ws.registries import PageType, PayloadRestriction


def get_table_payload_restriction(
    user: AbstractUser, table_id: int, table: Optional[Table] = None
) -> Optional[PayloadRestriction]:
    """
    Fork hook: lets a permission manager that hides fields of a table from some users,
    do so in the realtime events and the views of that table as well. It's the
    counterpart of `get_additional_hidden_field_ids`. See PATCHES.md.

    :param user: The user that listens to the events of the table.
    :param table_id: The id of the table.
    :param table: The table itself, if it is already loaded.
    :return: The restriction, or None if the user may see everything in the table.
    """

    for name in settings.PERMISSION_MANAGERS:
        manager = permission_manager_type_registry.get(name)
        callback = getattr(manager, "get_table_payload_restriction", None)
        if callback is None:
            continue
        table = table or TableHandler().get_table(table_id)
        restriction = callback(user, table)
        if restriction is not None:
            return restriction
    return None


class TablePageType(PageType):
    type = "table"
    parameters = ["table_id"]

    def can_add(self, user, web_socket_id, table_id, **kwargs):
        """
        The user should only have access to this page if the table exists and if they
        have access to the table.
        """

        if not table_id:
            return False

        try:
            handler = TableHandler()
            table = handler.get_table(table_id)
            CoreHandler().check_permissions(
                user,
                ListenToAllDatabaseTableEventsOperationType.type,
                workspace=table.database.workspace,
                context=table,
            )
        except (TableDoesNotExist, PermissionException):
            return False

        return True

    def get_payload_restriction(self, user, table_id, **kwargs):
        return get_table_payload_restriction(user, table_id)

    def get_group_name(self, table_id, **kwargs):
        return f"table-{table_id}"

    def get_permission_channel_group_name(self, table_id, **kwargs):
        return f"permissions-table-{table_id}"


class PublicViewPageType(PageType):
    type = "view"
    parameters = ["slug", "token"]

    def can_add(self, user, web_socket_id, slug, token=None, **kwargs):
        """
        The user should only have access to this page if the view exists and:
        - the user have access to the workspace
        - the view is public and not password protected
        - the view is public, password protected and the token provided is valid.
        """

        if settings.DISABLE_ANONYMOUS_PUBLIC_VIEW_WS_CONNECTIONS:
            return False

        if not slug:
            return False

        try:
            handler = ViewHandler()
            view = handler.get_public_view_by_slug(
                user, slug, authorization_token=token
            )
        except (ViewDoesNotExist, NoAuthorizationToPubliclySharedView):
            return False

        view_type = view_type_registry.get_by_model(view.specific_class)
        if not view_type.when_shared_publicly_requires_realtime_events:
            return False

        return True

    def get_group_name(self, slug, **kwargs):
        return f"view-{slug}"


class RowPageType(PageType):
    type = "row"
    parameters = ["table_id", "row_id"]

    def can_add(self, user, web_socket_id, table_id, row_id, **kwargs):
        """
        The user should only have access to this page if the table and row exist
        and if he has access to the table.
        """

        if not table_id:
            return False

        try:
            handler = TableHandler()
            table = handler.get_table(table_id)
            CoreHandler().check_permissions(
                user,
                ListenToAllDatabaseTableEventsOperationType.type,
                workspace=table.database.workspace,
                context=table,
            )
            row_handler = RowHandler()
            row_handler.get_row(user, table, row_id)
        except (
            TableDoesNotExist,
            PermissionException,
            RowDoesNotExist,
        ):
            return False

        return True

    def get_payload_restriction(self, user, table_id, row_id, **kwargs):
        return get_table_payload_restriction(user, table_id)

    def get_group_name(self, table_id, row_id, *args, **kwargs):
        return f"table-{table_id}-row-{row_id}"

    def get_permission_channel_group_name(self, table_id, **kwargs):
        return f"permissions-table-{table_id}"
