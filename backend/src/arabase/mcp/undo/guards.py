"""Checks that a change may be undone or redone right now.

The handlers behind an action check the user's permissions themselves, and the caller
turns their refusal into an answer. What they don't check is whether the endpoint
protects the data, and whether somebody has worked on it since: undoing in the browser
simply overwrites that. An assistant must not, so these guards refuse instead.

Each guard gets the action before it is replayed and locks what it compares, so the
answer still holds when the replay runs in the same transaction. Reverting a creation
moves the item to the trash, where the user can restore it.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.db import OperationalError, connection
from django.db.models import Q, QuerySet

from arabase.mcp.protection.models import MCPProtectionMutationAudit
from arabase.mcp.protection.policy_state import MCPProtectionPolicyState
from arabase.mcp.undo.exceptions import UndoRefusal, UndoRefused
from arabase.mcp.undo.session import mcp_session_ids
from arabase.views.models import HtmlPageView
from jadawel.contrib.database.api.views.utils import get_additional_hidden_field_ids
from jadawel.contrib.database.fields.models import Field
from jadawel.contrib.database.mcp.services import get_table
from jadawel.contrib.database.rows.handler import RowHandler
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.contrib.database.views.models import View
from jadawel.contrib.database.views.registries import view_type_registry
from jadawel.core.action.models import Action
from jadawel.core.encoders import JSONEncoderSupportingDataClasses
from jadawel.core.mcp.models import MCPEndpoint
from jadawel.core.models import Application
from jadawel.core.psycopg import sql

_LOCK_TIMEOUT = "5s"

# The changes that write to rows that were there already.
_ROW_WRITES = (
    "update_row",
    "update_rows",
    "import_rows",
    "edit_form_row",
    "sync_data_sync_table",
)


@dataclass(frozen=True)
class Replay:
    """One action that is about to be undone or redone."""

    endpoint: MCPEndpoint
    policy: MCPProtectionPolicyState
    action: Action
    redo: bool
    # Whether the user asked for it in Jadawel itself, instead of an assistant.
    by_person: bool = False

    @property
    def params(self) -> dict[str, Any]:
        return self.action.params

    @property
    def protected_field_ids(self) -> set[int]:
        return {field.field_id for field in self.policy.protected_fields}

    def refuse_if(self, condition: bool, reason: UndoRefusal) -> None:
        if condition:
            raise UndoRefused(reason)

    def get_table(self) -> Table:
        """The table, if the user can still see it in the endpoint's workspace."""

        try:
            return get_table(
                self.endpoint.user, self.endpoint.workspace, self.params["table_id"]
            )
        except Table.DoesNotExist:
            raise UndoRefused(UndoRefusal.MISSING)


def _as_stored(value: Any) -> Any:
    """The value as it looks in an action's params, for a comparison with those."""

    value = json.loads(json.dumps(value, cls=JSONEncoderSupportingDataClasses))
    if isinstance(value, list) and all(isinstance(item, int) for item in value):
        # Relations, which come back in no particular order.
        return sorted(value)
    return value


def _check_rows_unchanged(
    replay: Replay, expected_rows: list[dict[str, Any]], *, whole_rows: bool
) -> None:
    """
    :param expected_rows: The rows with the cells as the assistant left them.
    :param whole_rows: True when the rows are about to be removed, so a value in any
        other field counts as a change too.
    """

    table = replay.get_table()
    model = table.get_model()
    hidden_field_ids = get_additional_hidden_field_ids(replay.endpoint.user, table)
    fields = {
        field_object["name"]: field_object
        for field_object in model.get_field_objects(include_trash=True)
        if not field_object["type"].read_only
    }
    expected_by_id = {row["id"]: row for row in expected_rows}

    if not whole_rows:
        field_ids = {
            fields[name]["field"].id
            for row in expected_rows
            for name in row
            if name in fields
        }
        replay.refuse_if(
            bool(field_ids & replay.protected_field_ids), UndoRefusal.PROTECTED
        )
        replay.refuse_if(bool(field_ids & hidden_field_ids), UndoRefusal.NO_PERMISSION)

    rows = list(RowHandler().get_rows_for_update(model, list(expected_by_id)))
    replay.refuse_if(len(rows) != len(expected_by_id), UndoRefusal.MISSING)
    for row in rows:
        expected = expected_by_id[row.id]
        for name, field_object in fields.items():
            if name not in expected and not whole_rows:
                continue
            current = _as_stored(
                field_object["type"].get_internal_value_from_db(row, name)
            )
            if name in expected:
                changed = current != _as_stored(expected[name])
            else:
                # Added after the row, so somebody may have filled it in.
                changed = bool(current)
            replay.refuse_if(changed, UndoRefusal.CHANGED_SINCE)


def _check_update_rows(replay: Replay) -> None:
    params = replay.params
    expected = (
        list(params["original_rows_values_by_id"].values())
        if replay.redo
        else params["row_values"]
    )
    _check_rows_unchanged(replay, expected, whole_rows=False)


def _check_create_rows(replay: Replay) -> None:
    if replay.redo:
        replay.get_table()
    else:
        _check_rows_unchanged(replay, replay.params["rows_values"], whole_rows=True)


def _check_delete_rows(replay: Replay) -> None:
    table = replay.get_table()
    if not replay.redo:
        return
    rows = replay.params["rows_values"]
    if any(row.keys() == {"id"} for row in rows):
        # The values were left out, because the table has protected fields.
        replay.refuse_if(
            _rows_changed_since(replay, table, replay.params["row_ids"]),
            UndoRefusal.CHANGED_SINCE,
        )
    else:
        _check_rows_unchanged(replay, rows, whole_rows=True)


def _lock_rows(model) -> None:
    """
    Lets nobody write to the table until the replay is done. Without it a cell could
    change after it was compared and before the column or table it is in goes away.
    """

    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("SET LOCAL lock_timeout = {}").format(sql.Literal(_LOCK_TIMEOUT))
        )
        try:
            cursor.execute(
                sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(
                    sql.Identifier(model._meta.db_table)
                )
            )
        except OperationalError as exc:
            raise UndoRefused(UndoRefusal.BUSY) from exc
        cursor.execute("SET LOCAL lock_timeout TO DEFAULT")


def _own_actions_that_cancel_out(replay: Replay) -> QuerySet[Action]:
    """
    The endpoint's other changes that ended up as they were when this one was made or
    undone: later ones that were undone since, or earlier ones that were redone since.
    They touched the same data, but left nothing newer in it.
    """

    own = Action.objects.filter(
        user_id=replay.endpoint.user_id, session__in=mcp_session_ids(replay.endpoint)
    )
    if replay.redo:
        return own.filter(
            created_on__lt=replay.action.created_on, undone_at__isnull=True
        )
    return own.filter(created_on__gt=replay.action.created_on, undone_at__isnull=False)


def _rows_changed_since(
    replay: Replay, table: Table, row_ids: list[int] | None = None
) -> bool:
    """
    Whether a row was changed after the action. Undoing the assistant's own later
    changes touches rows as well, and that alone doesn't count. It does hide when
    anybody else changed the row, so those changes are looked up too.

    :param row_ids: The rows that matter, by default all of them.
    """

    model = table.get_model()
    _lock_rows(model)
    rows = model.objects.all()
    if row_ids is not None:
        rows = rows.filter(id__in=row_ids)
    since = replay.action.updated_on
    cancelled = _own_actions_that_cancel_out(replay)

    own = {}
    for own_row_ids, updated_on in cancelled.filter(
        type="update_rows", params__table_id=table.id, updated_on__gt=since
    ).values_list("params__row_ids", "updated_on"):
        for row_id in own_row_ids:
            own[row_id] = max(own.get(row_id, updated_on), updated_on)
    if any(
        row_id not in own or updated_on > own[row_id]
        for row_id, updated_on in rows.filter(updated_on__gt=since)
        .values_list("id", "updated_on")
        .iterator()
    ):
        return True

    # Actions are cleaned up by their last change, and this one is older than those.
    others = (
        Action.objects.filter(
            type__in=_ROW_WRITES, params__table_id=table.id, updated_on__gt=since
        )
        .exclude(id=replay.action.id)
        .exclude(id__in=cancelled.values("id"))
        .values_list("params__row_ids", "params__row_id")
    )
    for changed_row_ids, changed_row_id in others:
        if changed_row_ids is None and changed_row_id is None:
            return True
        if rows.filter(id__in=changed_row_ids or [changed_row_id]).exists():
            return True
    # An assistant's writes to a protected table leave no action, only this.
    return MCPProtectionMutationAudit.objects.filter(
        tool_type="update_rows", table_id=table.id, created_on__gt=since
    ).exists()


def _field_changed_since(replay: Replay) -> bool:
    """
    Whether another change of the field came after this one and is still in effect. The
    action of an undo is the one that was undone, so for everybody else its latest
    change counts and not when it was first made.
    """

    changes = Action.objects.filter(
        type="update_field", params__field_id=replay.params["field_id"]
    ).exclude(id=replay.action.id)
    own = Q(
        user_id=replay.endpoint.user_id, session__in=mcp_session_ids(replay.endpoint)
    )
    return (
        changes.filter(updated_on__gt=replay.action.updated_on).exclude(own).exists()
        or changes.filter(
            own, created_on__gt=replay.action.created_on, undone_at__isnull=True
        ).exists()
    )


def _check_field_not_protected(replay: Replay) -> None:
    replay.refuse_if(
        replay.params["field_id"] in replay.protected_field_ids, UndoRefusal.PROTECTED
    )


def _check_create_field(replay: Replay) -> None:
    table = replay.get_table()
    _check_field_not_protected(replay)
    if replay.redo:
        return

    replay.refuse_if(_field_changed_since(replay), UndoRefusal.CHANGED_SINCE)
    model = table.get_model()
    _lock_rows(model)
    field_object = model._field_objects.get(replay.params["field_id"])
    replay.refuse_if(field_object is None, UndoRefusal.MISSING)
    if field_object["type"].read_only:
        return
    name = field_object["name"]
    model_field = model._meta.get_field(name)
    empty = field_object["type"].empty_query(name, model_field, field_object["field"])
    default = model_field.get_default() if model_field.has_default() else None
    if default is not None:
        empty |= Q(**{name: default})
    replay.refuse_if(model.objects.exclude(empty).exists(), UndoRefusal.CHANGED_SINCE)


def _check_delete_field(replay: Replay) -> None:
    table = replay.get_table()
    _check_field_not_protected(replay)
    if replay.redo:
        replay.refuse_if(
            _field_changed_since(replay) or _rows_changed_since(replay, table),
            UndoRefusal.CHANGED_SINCE,
        )


def _check_update_field(replay: Replay) -> None:
    table = replay.get_table()
    params = replay.params
    _check_field_not_protected(replay)
    field = (
        Field.objects.select_for_update(of=("self",))
        .filter(id=params["field_id"], table=table)
        .first()
    )
    replay.refuse_if(field is None, UndoRefusal.MISSING)
    replay.refuse_if(
        field.id in get_additional_hidden_field_ids(replay.endpoint.user, table),
        UndoRefusal.NO_PERMISSION,
    )
    # The action doesn't keep the new properties, so they can't be compared.
    replay.refuse_if(_field_changed_since(replay), UndoRefusal.CHANGED_SINCE)
    # The replay puts a backup of the whole column back.
    replay.refuse_if(
        params["backup_data"] is not None and _rows_changed_since(replay, table),
        UndoRefusal.CHANGED_SINCE,
    )


def _check_no_protected_field_in_table(replay: Replay) -> None:
    replay.refuse_if(
        Field.objects_and_trash.filter(
            id__in=replay.protected_field_ids, table_id=replay.params["table_id"]
        ).exists(),
        UndoRefusal.PROTECTED,
    )


def _check_create_table(replay: Replay) -> None:
    _check_no_protected_field_in_table(replay)
    if replay.redo:
        return
    table = replay.get_table()
    since = replay.action.updated_on
    replay.refuse_if(
        _rows_changed_since(replay, table)
        or Field.objects.filter(table=table, created_on__gt=since).exists(),
        UndoRefusal.CHANGED_SINCE,
    )


def _check_delete_table(replay: Replay) -> None:
    _check_no_protected_field_in_table(replay)
    if replay.redo:
        table = replay.get_table()
        replay.refuse_if(
            _rows_changed_since(replay, table)
            or Field.objects.filter(
                table=table, created_on__gt=replay.action.updated_on
            ).exists(),
            UndoRefusal.CHANGED_SINCE,
        )


def _check_update_table(replay: Replay) -> None:
    replay.get_table()
    params = replay.params
    table = Table.objects.select_for_update(of=("self",)).get(id=params["table_id"])
    expected = params["original_table_name"] if replay.redo else params["table_name"]
    replay.refuse_if(table.name != expected, UndoRefusal.CHANGED_SINCE)


def _check_create_application(replay: Replay) -> None:
    if replay.redo:
        return
    application = Application.objects.filter(
        id=replay.params["application_id"], workspace=replay.endpoint.workspace
    ).first()
    replay.refuse_if(application is None, UndoRefusal.MISSING)
    # Tables the assistant added were undone before this.
    replay.refuse_if(
        Table.objects.filter(database_id=application.id).exists(),
        UndoRefusal.CHANGED_SINCE,
    )


def _get_view_for_update(replay: Replay) -> View:
    replay.get_table()
    view = (
        View.objects.select_for_update(of=("self",))
        .filter(id=replay.params["view_id"], table_id=replay.params["table_id"])
        .first()
    )
    replay.refuse_if(view is None, UndoRefusal.MISSING)
    return view.specific


def _check_create_view(replay: Replay) -> None:
    if replay.redo:
        replay.get_table()
        return
    view = _get_view_for_update(replay)
    # HTML that the assistant published was undone before this, so what is left was
    # approved or written by a person.
    replay.refuse_if(
        view.public or (isinstance(view, HtmlPageView) and bool(view.html)),
        UndoRefusal.CHANGED_SINCE,
    )


def _check_update_view(replay: Replay) -> None:
    view = _get_view_for_update(replay)
    expected = replay.params["original_data" if replay.redo else "data"]
    current = ViewHandler()._get_prepared_values_for_data(
        view_type_registry.get_by_model(view), view, expected.keys()
    )
    replay.refuse_if(
        _as_stored(current) != _as_stored(expected), UndoRefusal.CHANGED_SINCE
    )


def _check_page(replay: Replay) -> None:
    # The action compares the page with its digest itself, under a lock.
    replay.get_table()


# The tools that make each kind of change. An assistant may only replay what it could
# still do: a connection that was cut back to reading can't write through `redo`.
_TOOLS: dict[str, set[str]] = {
    "create_rows": {"create_rows"},
    "update_rows": {"update_rows"},
    "delete_rows": {"delete_rows"},
    "create_field": {"create_fields", "create_table"},
    "update_field": {"update_fields"},
    "delete_field": {"delete_fields"},
    "create_table": {"create_table"},
    "update_table": {"update_table"},
    "delete_table": {"delete_table"},
    "create_application": {"create_database"},
    "create_view": {"create_page_view"},
    "update_view": {"update_page_view"},
    "update_mcp_page_view": {
        "create_page_view",
        "update_page_view",
        "restore_page_view_revision",
    },
}

_GUARDS: dict[str, Callable[[Replay], None]] = {
    "create_rows": _check_create_rows,
    "update_rows": _check_update_rows,
    "delete_rows": _check_delete_rows,
    "create_field": _check_create_field,
    "update_field": _check_update_field,
    "delete_field": _check_delete_field,
    "create_table": _check_create_table,
    "update_table": _check_update_table,
    "delete_table": _check_delete_table,
    "create_application": _check_create_application,
    "create_view": _check_create_view,
    "update_view": _check_update_view,
    "update_mcp_page_view": _check_page,
}


def is_undoable(action_type: str) -> bool:
    """An action without a guard can't be proven safe to replay, so it never is."""

    return action_type in _GUARDS


def _is_tool_allowed(endpoint: MCPEndpoint, action_type: str) -> bool:
    if endpoint.allowed_tools is None:
        return endpoint.oauth_client_id is None
    return bool(_TOOLS[action_type] & set(endpoint.allowed_tools))


def check_replay(replay: Replay) -> None:
    """
    :raises UndoRefused: When the action must be left as it is.
    """

    replay.refuse_if(
        replay.action.workspace_id != replay.endpoint.workspace_id
        or replay.action.user_id != replay.endpoint.user_id,
        UndoRefusal.MISSING,
    )
    if replay.action.type == "mcp_change_without_undo":
        raise UndoRefused(UndoRefusal(replay.params["reason"]))
    replay.refuse_if(not is_undoable(replay.action.type), UndoRefusal.NOT_TRACKED)
    replay.refuse_if(
        not replay.by_person
        and not _is_tool_allowed(replay.endpoint, replay.action.type),
        UndoRefusal.TOOL_NOT_ALLOWED,
    )
    _GUARDS[replay.action.type](replay)
