"""The shape of a manifest and the set operations on it.

``{"kit": bool, "tables": [{"key", "table_id", "fields", "rights"}], "screens":
[{"key", "title"}]}``. ``fields`` is a list of field ids, or None in a request for
"every field there is when a person approves". An approved manifest always lists
its fields, so a field added to the table later is not included by itself.
"""

import re
from typing import Any, Optional

from arabase.views.app.constants import (
    MAX_FIELDS,
    MAX_SCREENS,
    MAX_TABLES,
    MAX_TITLE_LENGTH,
    READ,
    RIGHTS,
)
from arabase.views.app.exceptions import InvalidPageAppManifest

KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _known_keys(value: dict, allowed: set, what: str) -> None:
    unknown = sorted(str(key) for key in set(value) - allowed)
    if unknown:
        raise InvalidPageAppManifest(
            f"{what} has no setting {', '.join(unknown)}. "
            f"It takes: {', '.join(sorted(allowed))}."
        )


def _keys(items: Any, what: str, maximum: int) -> list:
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise InvalidPageAppManifest(f"'{what}' must be a list of objects.")
    if len(items) > maximum:
        raise InvalidPageAppManifest(f"'{what}' may hold at most {maximum} items.")
    keys = [item.get("key") for item in items]
    for key in keys:
        if not isinstance(key, str) or not KEY.match(key):
            raise InvalidPageAppManifest(
                f"Every item of '{what}' needs a 'key': a letter, then at most 39 "
                "letters, digits, '_' or '-'."
            )
    if len(set(keys)) != len(keys):
        raise InvalidPageAppManifest(f"Every 'key' in '{what}' must be different.")
    return items


def clean_manifest(value: Any) -> dict:
    """Return the manifest in its stored form.

    :raises InvalidPageAppManifest: with a sentence an assistant can act on.
    """

    if not isinstance(value, dict):
        raise InvalidPageAppManifest("'app' must be an object.")
    _known_keys(value, {"kit", "tables", "screens"}, "'app'")

    tables = []
    for item in _keys(value.get("tables") or [], "tables", MAX_TABLES):
        _known_keys(item, {"key", "table_id", "fields", "rights"}, "A table")
        rights = item.get("rights")
        if (
            not isinstance(rights, list)
            or not rights
            or any(right not in RIGHTS for right in rights)
        ):
            raise InvalidPageAppManifest(
                f"'rights' of table '{item['key']}' must list one or more of "
                "read, add, edit."
            )
        if "edit" in rights and READ not in rights:
            raise InvalidPageAppManifest(
                f"Table '{item['key']}': 'edit' needs 'read' as well."
            )
        if not _is_id(item.get("table_id")):
            raise InvalidPageAppManifest(
                f"Table '{item['key']}' needs a 'table_id' number."
            )
        fields = item.get("fields")
        if fields is not None:
            if not isinstance(fields, list) or not all(_is_id(f) for f in fields):
                raise InvalidPageAppManifest(
                    f"'fields' of table '{item['key']}' must be a list of field ids."
                )
            if not fields or len(fields) > MAX_FIELDS:
                raise InvalidPageAppManifest(
                    f"'fields' of table '{item['key']}' must hold 1 to "
                    f"{MAX_FIELDS} fields. Leave it out for all of them."
                )
            fields = sorted(set(fields))
        tables.append(
            {
                "key": item["key"],
                "table_id": item["table_id"],
                "fields": fields,
                "rights": [right for right in RIGHTS if right in rights],
            }
        )

    screens = []
    for item in _keys(value.get("screens") or [], "screens", MAX_SCREENS):
        _known_keys(item, {"key", "title"}, "A screen")
        title = item.get("title", item["key"])
        if (
            not isinstance(title, str)
            or len(title) > MAX_TITLE_LENGTH
            or not title.isprintable()
        ):
            raise InvalidPageAppManifest(
                f"The 'title' of screen '{item['key']}' must be text of at most "
                f"{MAX_TITLE_LENGTH} printable characters."
            )
        screens.append({"key": item["key"], "title": title})

    kit = value.get("kit", False)
    if not isinstance(kit, bool):
        raise InvalidPageAppManifest("'kit' must be true or false.")
    return {"kit": kit, "tables": tables, "screens": screens}


def is_empty(manifest: dict) -> bool:
    return not (manifest["tables"] or manifest["screens"] or manifest["kit"])


def tables_by_identity(manifest: Optional[dict]) -> dict:
    """A right belongs to a key *and* a table: pointing a key at another table
    is asking for something new."""

    return {
        (table["key"], table["table_id"]): table
        for table in (manifest or {}).get("tables", [])
    }


def narrow(approved: dict, requested: dict) -> dict:
    """The part of an approval that is still asked for."""

    wanted = tables_by_identity(requested)
    tables = []
    for identity, table in tables_by_identity(approved).items():
        request = wanted.get(identity)
        if request is None:
            continue
        rights = [right for right in table["rights"] if right in request["rights"]]
        fields = table["fields"]
        if request["fields"] is not None:
            fields = [field for field in fields if field in request["fields"]]
        if rights and fields:
            tables.append({**table, "rights": rights, "fields": fields})
    return {**requested, "tables": tables}


def asks_for_more(requested: dict, approved: Optional[dict]) -> bool:
    """Whether a person still has to approve something."""

    allowed = tables_by_identity(approved)
    for identity, request in tables_by_identity(requested).items():
        table = allowed.get(identity)
        if table is None or set(request["rights"]) - set(table["rights"]):
            return True
        if set(request["fields"] or []) - set(table["fields"]):
            return True
    return False
