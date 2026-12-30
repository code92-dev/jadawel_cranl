"""Keeps the link of an edit row field away from a viewer.

A `form_view_edit_row` field shows a signed link that opens its row in a form. The link
is the right to change the row: it asks for no account. A viewer who could read it would
only have to open it in a window where they aren't signed in, so for them the field
isn't there. Core asks for the hidden fields of a person at the same places as for a
table guest, which is why both use the restriction of `table_access/realtime.py`.
"""

from dataclasses import dataclass
from typing import Any, Dict, Iterable, Optional, Set

from arabase.permissions.viewer_role import is_viewer
from arabase.table_access.realtime import FIELD_EVENTS, GuestTableRestriction, Payload


def hidden_field_ids_for_viewer(
    user: Any, tables: Iterable[Any]
) -> Dict[int, Set[int]]:
    """The edit row fields per table, or nothing for anyone but a viewer."""

    from jadawel.contrib.database.fields.models import FormViewEditRowField

    hidden: Dict[int, Set[int]] = {table.id: set() for table in tables}
    table_ids = [
        table.id for table in tables if is_viewer(user, table.database.workspace_id)
    ]
    if table_ids:
        fields = FormViewEditRowField.objects.filter(table_id__in=table_ids)
        for field_id, table_id in fields.values_list("id", "table_id"):
            hidden[table_id].add(field_id)
    return hidden


@dataclass(frozen=True)
class ViewerTableRestriction(GuestTableRestriction):
    """Everything as it is, until the table has a field to leave out."""

    def restrict(
        self, payload: Payload, previous: Optional[GuestTableRestriction] = None
    ) -> Optional[Payload]:
        if self.sees_every_field and payload.get("type") not in FIELD_EVENTS:
            return payload
        return super().restrict(payload, previous)

    def restrict_view(self, view: Payload) -> Payload:
        return view if self.sees_every_field else super().restrict_view(view)


def get_viewer_restriction(user: Any, table: Any) -> Optional[ViewerTableRestriction]:
    """
    What a viewer sees of the events of the table, or None for anyone else. A table
    without such a field has a restriction too, because it can get one while the viewer
    has it open.
    """

    from jadawel.contrib.database.fields.models import Field

    if not is_viewer(user, table.database.workspace_id):
        return None

    hidden_field_ids = hidden_field_ids_for_viewer(user, [table])[table.id]
    field_ids = Field.objects.filter(table_id=table.id).values_list("id", flat=True)
    return ViewerTableRestriction(
        table_id=table.id,
        visible_field_ids=frozenset(set(field_ids) - hidden_field_ids),
        can_read_history=True,
        sees_every_field=not hidden_field_ids,
    )
