"""What an interactive page may do for one person, worked out on every call.

Four things have to agree, and each can only take away:

1. the approved manifest lists the table, the field and the right;
2. the person using the page has it themselves;
3. the person who approved it still has it;
4. no MCP policy in the workspace protects the field or anything it is made of.

On top of that the document must be the one that was approved. A page is code: a
member who can edit it could otherwise use whatever an administrator who opens it
may do.
"""

import hashlib
import json
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Iterable, Optional

from django.contrib.auth.models import AbstractUser

from arabase.mcp.protection.models import MCPProtectedField
from arabase.mcp.protection.policy_state import (
    MCPProtectedFieldBinding,
    protected_output_fields,
)
from arabase.permissions.viewer_role import WORKSPACE_USER_PERMISSION_VIEWER
from arabase.views.app.constants import (
    ADD,
    EDIT,
    EXCLUDED_FIELD_TYPES,
    READ,
    READ_ONLY_FIELD_TYPES,
)
from arabase.views.app.exceptions import PageAppError
from arabase.views.app.manifest import is_empty, tables_by_identity
from arabase.views.models import HtmlPageView, PageApp
from jadawel.contrib.database.api.views.utils import (
    get_hidden_field_ids_for_table_user,
)
from jadawel.contrib.database.fields.operations import WriteFieldValuesOperationType
from jadawel.contrib.database.fields.registries import field_type_registry
from jadawel.contrib.database.rows.operations import UpdateDatabaseRowOperationType
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.table.operations import (
    CreateRowDatabaseTableOperationType,
    ListRowsDatabaseTableOperationType,
)
from jadawel.core.handler import CoreHandler
from jadawel.core.models import WorkspaceUser
from jadawel.core.types import PermissionCheck

RIGHT_OPERATIONS = {
    READ: ListRowsDatabaseTableOperationType.type,
    ADD: CreateRowDatabaseTableOperationType.type,
    EDIT: UpdateDatabaseRowOperationType.type,
}


def document_digest(html: str, allow_external_resources: bool) -> str:
    """Identifies a page's code, and where it may load more code from."""

    content = json.dumps([html, bool(allow_external_resources)])
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def view_digest(view: HtmlPageView) -> str:
    return document_digest(view.html, view.allow_external_resources)


def get_page_app(view: HtmlPageView) -> Optional[PageApp]:
    """The page's settings, or None for a page that asks for nothing. The row of a
    page that stopped asking stays, so its counters never start over."""

    page_app = (
        PageApp.objects.filter(view_id=view.id).select_related("approved_by").first()
    )
    if page_app is None or is_empty(page_app.requested_manifest):
        return None
    return page_app


def get_requested_manifest(view: HtmlPageView) -> Optional[dict]:
    page_app = get_page_app(view)
    return page_app.requested_manifest if page_app else None


def workspace_tables(workspace_id: int, table_ids: Iterable[int]) -> dict[int, Table]:
    """Only tables of this workspace, so a foreign id is simply not there."""

    tables = Table.objects.filter(
        id__in=set(table_ids),
        database__workspace_id=workspace_id,
        database__trashed=False,
    ).select_related("database__workspace")
    return {table.id: table for table in tables}


def protected_field_ids(workspace_id: int, table_ids: Iterable[int]) -> dict:
    """The fields any MCP policy of the workspace keeps from an assistant.

    A page is usually written by an assistant and can send what it is handed
    elsewhere, so it is treated like one, whichever endpoint wrote it. None for a
    table whose lineage cannot be proven: nothing of it is given out.

    A viewer may keep fields from their own assistant, which takes them from no page:
    they would change it for everyone. A field somebody else protects stays protected.
    """

    viewers = WorkspaceUser.objects.filter(
        workspace_id=workspace_id, permissions=WORKSPACE_USER_PERMISSION_VIEWER
    )
    bindings = tuple(
        MCPProtectedFieldBinding(
            field_id=field_id, table_id=table_id, field_name=name, field_type=""
        )
        for field_id, table_id, name in MCPProtectedField.objects.filter(
            policy__endpoint__workspace_id=workspace_id
        )
        .exclude(policy__endpoint__user_id__in=viewers.values("user_id"))
        .values_list("field_id", "field__table_id", "field__name")
    )
    result = {}
    for table_id in table_ids:
        if not bindings:
            result[table_id] = set()
            continue
        try:
            result[table_id] = {
                item.field_id
                for item in protected_output_fields(table_id, bindings, workspace_id)
            }
        except Exception:
            result[table_id] = None
    return result


@dataclass
class PersonAccess:
    """What one person may do in one table themselves."""

    rights: set = dataclass_field(default_factory=set)
    visible: set = dataclass_field(default_factory=set)
    writable: set = dataclass_field(default_factory=set)


def is_usable(field) -> bool:
    return field_type_registry.get_by_model(field).type not in EXCLUDED_FIELD_TYPES


def is_field_read_only(field) -> bool:
    field_type = field_type_registry.get_by_model(field)
    return bool(
        field_type.read_only
        or field.read_only
        or field_type.type in READ_ONLY_FIELD_TYPES
    )


def table_fields(table: Table) -> dict:
    """Every live field of a table that could ever be given to a page."""

    fields = {}
    for field_object in table.get_model()._field_objects.values():
        if is_usable(field_object["field"]):
            fields[field_object["field"].id] = field_object["field"]
    return fields


def person_access(user: Optional[AbstractUser], table: Table) -> PersonAccess:
    if user is None or not user.is_active or user.profile.to_be_deleted:
        return PersonAccess()
    checks = {
        right: PermissionCheck(user, operation, table)
        for right, operation in RIGHT_OPERATIONS.items()
    }
    fields = table_fields(table)
    field_checks = {
        field_id: PermissionCheck(user, WriteFieldValuesOperationType.type, field)
        for field_id, field in fields.items()
        if not is_field_read_only(field)
    }
    allowed = CoreHandler().check_multiple_permissions(
        [*checks.values(), *field_checks.values()],
        workspace=table.database.workspace,
    )
    rights = {right for right, check in checks.items() if allowed.get(check) is True}
    if not rights:
        return PersonAccess()
    hidden = get_hidden_field_ids_for_table_user(user, table) or set()
    visible = set(fields) - set(hidden)
    return PersonAccess(
        rights=rights,
        visible=visible,
        writable={
            field_id
            for field_id, check in field_checks.items()
            if field_id in visible and allowed.get(check) is True
        },
    )


def lacks(user: AbstractUser, table: Table, rights, field_ids) -> bool:
    """Whether a person misses any part of what a manifest gives. Fields that are
    not there now are not judged, so the caller must not give those."""

    access = person_access(user, table)
    fields = table_fields(table)
    wanted = {field_id for field_id in field_ids if field_id in fields}
    if set(rights) - access.rights or wanted - access.visible:
        return True
    if set(rights) & {ADD, EDIT}:
        writable = {f for f in wanted if not is_field_read_only(fields[f])}
        return bool(writable - access.writable)
    return False


def manifest_to_carry(
    user: AbstractUser, view: HtmlPageView, manifest: dict
) -> Optional[dict]:
    """What is left of an approved manifest once this person changed the page, or
    None when they do not hold every right in it themselves.

    A field that is not there now, such as one in the trash, is left out: nobody can
    tell whether they may see it, and it would come back with their code.
    """

    entries = manifest["tables"]
    tables = workspace_tables(
        view.table.database.workspace_id, [entry["table_id"] for entry in entries]
    )
    carried = []
    for entry in entries:
        table = tables.get(entry["table_id"])
        if table is None:
            return None
        there = table_fields(table)
        fields = [field_id for field_id in entry["fields"] if field_id in there]
        if not fields or lacks(user, table, entry["rights"], fields):
            return None
        carried.append({**entry, "fields": fields})
    return {**manifest, "tables": carried}


@dataclass
class AppTable:
    """One table as this person gets it through the page."""

    key: str
    table: Table
    fields: dict
    writable: set
    can: dict
    approver_rights: set


class PageAppAccess:
    """The access of one person to one page, for one call."""

    def __init__(self, view: HtmlPageView, user: AbstractUser):
        self.view = view
        self.user = user
        self.page_app = get_page_app(view)
        self.reason = self._reason()
        self.tables = {} if self.reason else self._tables()
        self.can_save = any(
            table.can[ADD] or table.can[EDIT] for table in self.tables.values()
        )
        self.readable = self.reason is None
        if self.readable and not self.can_save:
            # Nothing left of what the approver held: somebody has to approve anew.
            self.readable = any(t.approver_rights for t in self.tables.values())
            self.reason = "not_allowed" if self.readable else "not_approved"

    def _reason(self) -> Optional[str]:
        page_app = self.page_app
        if page_app is None or not page_app.requested_manifest["tables"]:
            return "off"
        if (
            page_app.approved_manifest is None
            or page_app.approved_by is None
            or not page_app.approved_manifest["tables"]
        ):
            return "not_approved"
        if page_app.approved_digest != view_digest(self.view):
            return "changed"
        return None

    def _tables(self) -> dict:
        entries = self.page_app.approved_manifest["tables"]
        workspace_id = self.view.table.database.workspace_id
        ids = [entry["table_id"] for entry in entries]
        tables = workspace_tables(workspace_id, ids)
        protected = protected_field_ids(workspace_id, tables)
        result = {}
        for entry in entries:
            table = tables.get(entry["table_id"])
            if table is None or protected[table.id] is None:
                continue
            person = person_access(self.user, table)
            approver = person_access(self.page_app.approved_by, table)
            field_ids = (
                set(entry["fields"])
                & person.visible
                & approver.visible - protected[table.id]
            )
            rights = set(entry["rights"]) & person.rights & approver.rights
            if not field_ids:
                rights = set()
            can = {right: right in rights for right in RIGHT_OPERATIONS}
            # Changing a row starts from the version that was read.
            can[EDIT] = can[EDIT] and can[READ]
            result[entry["key"]] = AppTable(
                key=entry["key"],
                table=table,
                fields={
                    field_id: field
                    for field_id, field in table_fields(table).items()
                    if field_id in field_ids
                },
                writable=field_ids & person.writable & approver.writable,
                can=can,
                approver_rights=approver.rights & set(entry["rights"]),
            )
        return result

    def require(self, key: str, right: str, document: Optional[str]) -> AppTable:
        """The table for one call, or a refusal.

        :param document: The digest of the document that is actually in the
            person's window. A window left open on an older one, written by
            somebody else, must not gain what was approved for this one.
        """

        if self.reason == "off":
            raise PageAppError("not_approved")
        if self.reason and not self.readable:
            raise PageAppError("not_approved", reason=self.reason)
        if document != self.page_app.approved_digest:
            raise PageAppError("not_approved", reason="stale")
        table = self.tables.get(key)
        if table is None:
            requested = tables_by_identity(self.page_app.requested_manifest)
            waiting = any(name == key for name, _table_id in requested)
            raise PageAppError("not_approved" if waiting else "not_allowed")
        if not table.can[right]:
            allowed = tables_by_identity(self.page_app.approved_manifest)
            entry = allowed[(key, table.table.id)]
            if right in entry["rights"] and right not in table.approver_rights:
                raise PageAppError("not_approved")
            raise PageAppError("not_allowed")
        return table
