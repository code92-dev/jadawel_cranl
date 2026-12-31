"""Puts the changes made through an edit row link into the history of the row."""

import json
from copy import copy
from typing import Iterable, List

from django.contrib.auth.models import AnonymousUser

from jadawel.contrib.database.rows.actions import UpdateRowsActionType
from jadawel.contrib.database.rows.history_providers import UpdateRowsHistoryProvider
from jadawel.contrib.database.rows.models import RowHistory
from jadawel.contrib.database.rows.types import ActionData
from jadawel.contrib.database.views.actions import EditFormRowActionType
from jadawel.core.action.signals import ActionCommandType
from jadawel.core.encoders import JSONEncoderSupportingDataClasses
from jadawel.core.models import WorkspaceUser
from jadawel.core.types import AnyUser


class EditFormRowHistoryProvider(UpdateRowsHistoryProvider):
    """
    The same entries as for any other update of the row, which is what they are stored
    as. The link asks for no account, so only a member of the workspace is named.
    """

    type = EditFormRowActionType.type

    def get_row_history(self, user: AnyUser, params: ActionData) -> List[RowHistory]:
        is_member = WorkspaceUser.objects.filter(
            user_id=user.id, workspace__application=params.params["database_id"]
        ).exists()
        params = copy(params)
        # This action can't be undone, so unlike those that can it isn't stored first.
        params.params = json.loads(
            json.dumps(params.params, cls=JSONEncoderSupportingDataClasses)
        )
        return super().get_row_history(user if is_member else AnonymousUser(), params)

    def get_changed_rows(
        self, command_type: ActionCommandType, params: EditFormRowActionType.Params
    ) -> Iterable:
        update = UpdateRowsActionType.Params(
            table_id=params.table_id,
            table_name=params.table_name,
            database_id=params.database_id,
            database_name=params.database_name,
            row_ids=[params.row_id],
            row_values=[params.updated_values],
            original_rows_values_by_id={params.row_id: params.original_values},
            updated_fields_metadata_by_row_id={
                params.row_id: params.updated_fields_metadata
            },
        )
        return super().get_changed_rows(command_type, update)

    def get_row_history_entries(self, user, command_type, params, *args):
        return super().get_row_history_entries(
            user, command_type, self._as_update(params), *args
        )

    def get_related_rows_history(self, related_rows_diff, user, params):
        return super().get_related_rows_history(
            related_rows_diff, user, self._as_update(params)
        )

    def _as_update(self, params: ActionData) -> ActionData:
        params = copy(params)
        params.type = UpdateRowsActionType.type
        return params
