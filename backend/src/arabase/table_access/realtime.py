"""What a guest's open socket receives of a granted table, and what a view tells them.

Everyone who listens to a table receives the same payloads, with complete rows and
fields. A guest gets them through `GuestTableRestriction`, which leaves out the fields
that `hidden_fields.py` hides from them in the REST API. It is an allowlist twice over:
a field it does not know is left out, and so is an event it does not know. The REST API
passes each view through `restrict_view` as well, so both tell the same.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

from django.db import transaction

from arabase.permissions.table_grants import (
    ALLOWED_BY_LEVEL,
    table_grants_for,
    workspace_roles,
)
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from arabase.table_access.hidden_fields import hidden_field_ids_for_guest
from jadawel.ws.registries import PayloadRestriction
from jadawel.ws.tasks import broadcast_to_users, refresh_page_permissions

Payload = Dict[str, Any]

FIELD_KEY = re.compile(r"^field_(\d+)$")

# Carry nothing but ids and orders of the granted table and its views.
UNRESTRICTED_EVENTS = {
    "row_orders_recalculated",
    "views_reordered",
    "view_deleted",
    "view_filter_deleted",
    "view_filter_group_created",
    "view_filter_group_updated",
    "view_filter_group_deleted",
    "view_sort_deleted",
    "view_sortings_prioritized",
    "view_group_by_deleted",
    "view_group_bys_prioritized",
    "view_decoration_deleted",
    "force_view_rows_refresh",
}

FIELD_EVENTS = {"field_created", "field_restored", "field_updated", "field_deleted"}

# The properties of a view that hold the id of a single field.
VIEW_FIELD_KEYS = {"card_cover_image_field", "single_select_field"}

# The key of the object in the payload, and whether it changes which rows are listed.
VIEW_ITEM_EVENTS = {
    "view_filter": True,
    "view_sort": True,
    "view_group_by": True,
    "view_decoration": False,
}


@dataclass(frozen=True)
class GuestTableRestriction(PayloadRestriction):
    table_id: int
    visible_field_ids: frozenset
    can_read_history: bool
    sees_every_field: bool

    # -- values --------------------------------------------------------------

    def _is_visible_key(self, key: str) -> bool:
        if not key.startswith("field_"):
            return True
        match = FIELD_KEY.match(key)
        return match is not None and int(match[1]) in self.visible_field_ids

    def _values(self, values: Optional[Payload]) -> Payload:
        """A row, or anything else that is keyed by `field_{id}`."""

        return {
            key: value
            for key, value in (values or {}).items()
            if self._is_visible_key(key)
        }

    def _fields(self, fields: Iterable[Payload]) -> List[Payload]:
        return [field for field in fields if field["id"] in self.visible_field_ids]

    def _reads_hidden_field(self, value: Any) -> bool:
        """Whether a filter, sort, coloring, ... refers to a field out of sight."""

        if isinstance(value, dict):
            return any(
                item not in self.visible_field_ids
                if key in ("field", "field_id") and isinstance(item, int)
                else self._reads_hidden_field(item)
                for key, item in value.items()
            )
        if isinstance(value, list):
            return any(self._reads_hidden_field(item) for item in value)
        return False

    # -- events --------------------------------------------------------------

    def is_outdated_by(self, payload: Payload) -> bool:
        if payload.get("type") == "view_field_options_updated":
            # What a form asks for decides whether its edit links are hidden.
            return any("enabled" in item for item in payload["field_options"].values())
        if payload.get("type") not in FIELD_EVENTS:
            return False
        field = payload.get("field") or {}
        return payload.get("table_id", field.get("table_id")) == self.table_id

    def restrict(
        self, payload: Payload, previous: Optional["GuestTableRestriction"] = None
    ) -> Optional[Payload]:
        event = payload.get("type", "")
        if event in UNRESTRICTED_EVENTS:
            return payload
        if event in ("rows_created", "rows_updated", "rows_deleted"):
            return self._rows_event(payload)
        if event == "rows_ai_values_generation_error":
            return payload if payload["field_id"] in self.visible_field_ids else None
        if event == "row_history_updated":
            return self._row_history_event(payload)
        if event in FIELD_EVENTS:
            return self._field_event(payload, previous or self)
        if event in ("view_created", "view_updated"):
            return {**payload, "view": self.restrict_view(payload["view"])}
        if event == "view_field_options_updated":
            return {**payload, **self._field_options(payload)}
        for key, changes_rows in VIEW_ITEM_EVENTS.items():
            if event in (f"{key}_created", f"{key}_updated"):
                return self._view_item_event(payload, key, changes_rows)
        return None

    def _rows_event(self, payload: Payload) -> Payload:
        restricted = {**payload, "metadata": {}}
        for key in ("rows", "rows_before_update"):
            if key in payload:
                restricted[key] = [self._values(row) for row in payload[key]]
        if "updated_field_ids" in payload:
            restricted["updated_field_ids"] = [
                field_id
                for field_id in payload["updated_field_ids"]
                if field_id in self.visible_field_ids
            ]
        return restricted

    def _row_history_event(self, payload: Payload) -> Optional[Payload]:
        if not self.can_read_history:
            return None
        entry = dict(payload["row_history_entry"])
        for key in ("before", "after", "fields_metadata"):
            entry[key] = self._values(entry[key])
        if not entry["before"] and not entry["after"]:
            return None
        return {**payload, "row_history_entry": entry}

    def _field_event(
        self, payload: Payload, previous: "GuestTableRestriction"
    ) -> Optional[Payload]:
        related_fields = self._fields(payload["related_fields"])
        field_id = payload.get("field_id") or payload["field"]["id"]

        if payload["type"] != "field_deleted" and field_id in self.visible_field_ids:
            return {**payload, "related_fields": related_fields}

        if field_id in previous.visible_field_ids:
            # Deleted, or it started to read out of the granted tables.
            return {
                "type": "field_deleted",
                "table_id": self.table_id,
                "field_id": field_id,
                "related_fields": related_fields,
            }
        return None

    def _field_options(self, payload: Payload) -> Payload:
        return {
            "field_options": {
                field_id: self._without_hidden_conditions(options)
                for field_id, options in payload["field_options"].items()
                if int(field_id) in self.visible_field_ids
            }
        }

    def _without_hidden_conditions(self, options: Payload) -> Payload:
        """A question of a form can depend on the answer to another one."""

        if "conditions" not in options:
            return options
        return {
            **options,
            "conditions": [
                condition
                for condition in options["conditions"]
                if not self._reads_hidden_field(condition)
            ],
        }

    def restrict_view(self, view: Payload) -> Payload:
        restricted = dict(view)
        if not self.sees_every_field and "slug" in view:
            # The public page shows its fields to everyone with the link, also the
            # ones that are hidden from this guest.
            restricted.update(slug=None, public=False)
        for key in VIEW_FIELD_KEYS & view.keys():
            if view[key] not in self.visible_field_ids:
                restricted[key] = None
        for key in (
            "filters",
            "sortings",
            "group_bys",
            "decorations",
            "default_row_values",
        ):
            if key in view:
                restricted[key] = [
                    item for item in view[key] if not self._reads_hidden_field(item)
                ]
        if "field_options" in view:
            restricted.update(self._field_options(view))
        return restricted

    def _view_item_event(
        self, payload: Payload, key: str, changes_rows: bool
    ) -> Optional[Payload]:
        item = payload[key]
        if not self._reads_hidden_field(item):
            return payload
        if payload["type"] == f"{key}_updated":
            return {
                "type": f"{key}_deleted",
                "view_id": item["view"],
                f"{key}_id": item["id"],
            }
        if changes_rows:
            # The view lists other rows now, so have them fetched again.
            return {"type": "force_view_rows_refresh", "view_id": item["view"]}
        return None


def get_guest_restriction(user: Any, table: Any) -> Optional[GuestTableRestriction]:
    """What `user` may see of the events of `table`, or None if they're no guest."""

    from jadawel.contrib.database.fields.models import Field

    if not getattr(user, "is_authenticated", False):
        return None

    workspace_id = table.database.workspace_id
    if (
        workspace_roles(workspace_id, [user.id])[user.id]
        != WORKSPACE_USER_PERMISSION_GUEST
    ):
        return None

    level = table_grants_for(workspace_id, [user.id])[user.id].get(table.id)
    visible_field_ids = set()
    hidden_field_ids = set()
    if level is not None:
        hidden_field_ids = hidden_field_ids_for_guest(user, table)
        visible_field_ids = (
            set(Field.objects.filter(table_id=table.id).values_list("id", flat=True))
            - hidden_field_ids
        )

    return GuestTableRestriction(
        table_id=table.id,
        visible_field_ids=frozenset(visible_field_ids),
        sees_every_field=level is not None and not hidden_field_ids,
        can_read_history=(
            "database.table.read_row_history" in ALLOWED_BY_LEVEL.get(level, set())
        ),
    )


def refresh_realtime_access(user_ids: Iterable[int]) -> None:
    """Has the open sockets of the users follow a change of their access."""

    user_ids = list(user_ids)
    transaction.on_commit(lambda: refresh_page_permissions.delay(user_ids))


def announce_table_access(workspace_id: int, user_id: int) -> None:
    """Has the open pages of a guest load what they may do now, and ask to reload."""

    payload = {"type": "table_access_updated", "workspace_id": workspace_id}
    transaction.on_commit(lambda: broadcast_to_users.delay([user_id], payload))
