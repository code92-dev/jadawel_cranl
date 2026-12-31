"""Asking for, approving and withdrawing what an interactive page may do."""

import hashlib
import json
from dataclasses import dataclass
from typing import Optional

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import transaction
from django.utils import timezone

from arabase.views.app.access import (
    PageAppAccess,
    document_digest,
    get_page_app,
    is_field_read_only,
    lacks,
    manifest_to_carry,
    person_access,
    protected_field_ids,
    table_fields,
    view_digest,
    workspace_tables,
)
from arabase.views.app.constants import ADD, EDIT, RIGHTS
from arabase.views.app.exceptions import (
    InvalidPageAppManifest,
    PageAppApprovalRefused,
)
from arabase.views.app.manifest import (
    asks_for_more,
    clean_manifest,
    is_empty,
    narrow,
    tables_by_identity,
)
from arabase.views.models import HtmlPageView, PageApp
from arabase.views.realtime import announce_page_change
from jadawel.contrib.database.fields.registries import field_type_registry
from jadawel.contrib.database.table.models import Table
from jadawel.contrib.database.views.operations import UpdateViewOperationType
from jadawel.core.handler import CoreHandler
from jadawel.core.user.utils import is_user_impersonated


def page_url(view: HtmlPageView) -> str:
    """The page's own address, without Jadawel's menus. Opening it needs an
    account that may see the page; it holds no secret."""

    return f"{settings.PUBLIC_WEB_FRONTEND_URL.rstrip('/')}/page/{view.id}"


def can_change_page(user: AbstractUser, view: HtmlPageView) -> bool:
    return CoreHandler().check_permissions(
        user,
        UpdateViewOperationType.type,
        workspace=view.table.database.workspace,
        context=view,
        raise_permission_exceptions=False,
    )


def _check_can_change(user: AbstractUser, view: HtmlPageView) -> None:
    CoreHandler().check_permissions(
        user,
        UpdateViewOperationType.type,
        workspace=view.table.database.workspace,
        context=view,
    )


def _lock(view: HtmlPageView) -> tuple[HtmlPageView, Optional[PageApp]]:
    """The page as saved now, always locked in the same order: page, then app."""

    current = HtmlPageView.objects.select_for_update(of=("self",)).get(id=view.id)
    page_app = PageApp.objects.select_for_update().filter(view_id=view.id).first()
    return current, page_app


@dataclass
class AskedTable:
    """One requested table as it is now."""

    entry: dict
    # None when it is not there, or its protection cannot be worked out.
    table: Optional[Table]
    # What an approval would give: every field there is now when the request names
    # none, always without the protected ones.
    fields: dict
    protected: int = 0


def _asked_tables(view: HtmlPageView, requested: dict) -> list[AskedTable]:
    workspace_id = view.table.database.workspace_id
    tables = workspace_tables(
        workspace_id, [entry["table_id"] for entry in requested["tables"]]
    )
    protected = protected_field_ids(workspace_id, tables)
    result = []
    for entry in requested["tables"]:
        table = tables.get(entry["table_id"])
        if table is None or protected[table.id] is None:
            result.append(AskedTable(entry, None, {}))
            continue
        fields = table_fields(table)
        if entry["fields"] is not None:
            fields = {i: field for i, field in fields.items() if i in entry["fields"]}
        kept_back = set(fields) & protected[table.id]
        result.append(
            AskedTable(
                entry,
                table,
                {i: field for i, field in fields.items() if i not in kept_back},
                len(kept_back),
            )
        )
    return result


def _request_digest(
    view: HtmlPageView, page_app: PageApp, asked: list[AskedTable]
) -> str:
    """Identifies exactly what an approval would allow right now.

    It holds everything the approval screen shows (tables, fields and rights, with
    their names), the document, and the number of the request, which never comes
    back. So whatever happens while the screen is open makes it different.
    """

    content = [
        view.id,
        page_app.requested_version,
        view_digest(view),
        page_app.requested_manifest["kit"],
        page_app.requested_manifest["screens"],
        [
            [
                item.entry["key"],
                item.entry["table_id"],
                item.table.name if item.table else None,
                item.entry["rights"],
                sorted([field.id, field.name] for field in item.fields.values()),
            ]
            for item in asked
        ],
    ]
    return hashlib.sha256(json.dumps(content).encode("utf-8")).hexdigest()


class PageAppHandler:
    @transaction.atomic
    def request(
        self, user: AbstractUser, view: HtmlPageView, manifest: dict, via: str
    ) -> Optional[PageApp]:
        """Store what a page asks for. This never gives it anything.

        What is no longer asked for is taken away at once; anything new waits for
        a person to approve it.

        :raises InvalidPageAppManifest: when it is malformed, or names a table or
            field this person cannot reach. Those read the same as missing ones.
        """

        _check_can_change(user, view)
        manifest = clean_manifest(manifest)
        self._check_reachable(user, view, manifest)
        _view, page_app = _lock(view)
        if is_empty(manifest) and page_app is None:
            return None

        # Never deleted when nothing is asked for any more: the number of a request
        # must not come back.
        page_app = page_app or PageApp(view_id=view.id, revision=0, requested_version=0)
        if page_app.approved_manifest is not None:
            page_app.approved_manifest = narrow(page_app.approved_manifest, manifest)
        page_app.requested_manifest = manifest
        page_app.requested_version += 1
        page_app.requested_by = user
        page_app.requested_at = timezone.now()
        page_app.requested_via = via
        page_app.revision += 1
        if is_empty(manifest):
            _forget_approval(page_app)
        page_app.save()
        announce_page_change(user, view.id)
        return None if is_empty(manifest) else page_app

    def _check_reachable(
        self, user: AbstractUser, view: HtmlPageView, manifest: dict
    ) -> None:
        tables = workspace_tables(
            view.table.database.workspace_id,
            [entry["table_id"] for entry in manifest["tables"]],
        )
        for entry in manifest["tables"]:
            table = tables.get(entry["table_id"])
            access = person_access(user, table) if table else None
            if access is None or not access.rights:
                raise InvalidPageAppManifest(
                    f"Table {entry['table_id']} does not exist in this workspace."
                )
            unknown = set(entry["fields"] or []) - access.visible
            if unknown:
                raise InvalidPageAppManifest(
                    f"Table '{entry['key']}' has no field "
                    f"{', '.join(map(str, sorted(unknown)))} a page can use."
                )

    @transaction.atomic
    def approve(
        self, user: AbstractUser, view: HtmlPageView, request_digest: str
    ) -> PageApp:
        """Allow exactly the request, fields and document the person was shown.

        :param request_digest: From the approval that was shown (``describe``).
        :raises PageAppApprovalRefused: ``missing_rights`` when they lack a right
            themselves, ``changed`` when anything differs from what they saw,
            ``impersonated`` when it is a staff member signed in as them: the page
            would keep working in the name of a person who never said yes.
        """

        if is_user_impersonated(user):
            raise PageAppApprovalRefused("impersonated")

        _check_can_change(user, view)
        current, page_app = _lock(view)
        if page_app is None or not page_app.requested_manifest["tables"]:
            raise PageAppApprovalRefused("changed")

        asked = _asked_tables(current, page_app.requested_manifest)
        for item in asked:
            # With no fields named this is everything there is, which includes what
            # this person cannot see: then they are not the one who can approve it.
            if not item.fields or lacks(
                user, item.table, item.entry["rights"], item.fields
            ):
                raise PageAppApprovalRefused("missing_rights")
        if _request_digest(current, page_app, asked) != request_digest:
            raise PageAppApprovalRefused("changed")

        # The fields by id, so one added later is not part of it.
        page_app.approved_manifest = {
            **page_app.requested_manifest,
            "tables": [{**item.entry, "fields": sorted(item.fields)} for item in asked],
        }
        page_app.approved_version = page_app.requested_version
        page_app.approved_by = user
        page_app.approved_at = timezone.now()
        page_app.approved_digest = view_digest(current)
        page_app.withdrawn_at = None
        page_app.revision += 1
        page_app.save()
        return page_app

    def approve_for_owner(self, user: AbstractUser, view: HtmlPageView) -> bool:
        """Approve what a page asks for when the person already said yes to that: they
        connected Labib to build their apps (`arabase.labib`).

        It gives what they could give themselves, and nothing where more is at stake:
        a page others can open with a public link, one that may load things from
        elsewhere, or one whose approval a person took back still waits for them.

        :return: Whether the page now has everything it asks for.
        """

        view = HtmlPageView.objects.get(id=view.id)
        if view.public or view.allow_external_resources:
            return False
        page_app = get_page_app(view)
        if (
            page_app is None
            or page_app.withdrawn_at is not None
            or not page_app.requested_manifest["tables"]
        ):
            return False
        approval = self._approval(user, view, PageAppAccess(view, user))
        if approval["status"] == "approved":
            return True
        if not approval["can_approve"]:
            return False
        try:
            self.approve(user, view, approval["request_digest"])
        except PageAppApprovalRefused:
            return False
        return True

    @transaction.atomic
    def withdraw(self, user: AbstractUser, view: HtmlPageView) -> PageApp:
        """Take the approval back at once. The approver may always do so, also
        when they can no longer change the page."""

        _view, page_app = _lock(view)
        if page_app is None:
            raise PageAppApprovalRefused("changed")
        if page_app.approved_by_id != user.id:
            _check_can_change(user, view)
        _forget_approval(page_app)
        page_app.withdrawn_at = timezone.now()
        page_app.revision += 1
        page_app.save()
        return page_app

    def carry_approval(
        self, user: AbstractUser, view: HtmlPageView, values: dict
    ) -> None:
        """Keep an approval across an edit, just before that edit is saved.

        Only when the page was in its approved state until now and the person
        editing holds every approved right themselves: then the new code can do
        nothing they could not. Any way of changing a page that does not call this
        (undo in the browser, a restore, a new one) stops the page until it is approved again.
        Switching external resources on never keeps it: the person who approved it
        did not accept how much easier data then gets out. Approved fields that are in
        the trash are not carried.
        """

        if not {"html", "allow_external_resources"} & set(values):
            return
        if not PageApp.objects.filter(
            view_id=view.id, approved_manifest__isnull=False
        ).exists():
            return
        with transaction.atomic():
            current, page_app = _lock(view)
            if page_app.approved_manifest is None:
                return
            new_digest = document_digest(
                values.get("html", current.html),
                values.get(
                    "allow_external_resources", current.allow_external_resources
                ),
            )
            if (
                values.get("allow_external_resources")
                and not current.allow_external_resources
            ):
                return
            if page_app.approved_digest != view_digest(current) or (
                page_app.approved_digest == new_digest
            ):
                return
            carried = manifest_to_carry(user, view, page_app.approved_manifest)
            if carried is not None:
                page_app.approved_manifest = carried
                page_app.approved_digest = new_digest
                page_app.revision += 1
                page_app.save()

    # -----------------------------------------------------------------------
    # Descriptions
    # -----------------------------------------------------------------------

    def describe(self, user: AbstractUser, view: HtmlPageView) -> dict:
        """What this person's window needs, and for editors the approval."""

        access = PageAppAccess(view, user)
        page_app = access.page_app
        result = {
            "enabled": page_app is not None,
            "revision": page_app.revision if page_app else 0,
            "content_digest": view_digest(view),
            "runtime": self._runtime(user, access),
            "approval": None,
        }
        if page_app is not None and (
            can_change_page(user, view) or page_app.approved_by_id == user.id
        ):
            result["approval"] = self._approval(user, view, access)
        return result

    def _runtime(self, user: AbstractUser, access: PageAppAccess) -> dict:
        page_app = access.page_app
        key_by_table = {
            table.table.id: key
            for key, table in access.tables.items()
            if any(table.can.values())
        }
        return {
            "can_save": access.can_save,
            "reason": access.reason,
            "user": {"name": user.first_name},
            "screens": page_app.requested_manifest["screens"] if page_app else [],
            "tables": {
                key: {
                    "name": table.table.name,
                    "fields": [
                        self._field(table, field, key_by_table)
                        for field in sorted(
                            table.fields.values(),
                            key=lambda field: (
                                not field.primary,
                                field.order,
                                field.id,
                            ),
                        )
                    ],
                    "can": table.can,
                }
                for key, table in access.tables.items()
                if any(table.can.values())
            },
        }

    def _field(self, table, field, key_by_table: dict) -> dict:
        saves = table.can[ADD] or table.can[EDIT]
        result = {
            "id": field.id,
            "name": field.name,
            "type": field_type_registry.get_by_model(field).type,
            "order": field.order,
            "primary": field.primary,
            "readOnly": not saves
            or field.id not in table.writable
            or is_field_read_only(field),
        }
        if result["type"] in ("single_select", "multiple_select"):
            result["options"] = [
                {"id": option.id, "value": option.value, "color": option.color}
                for option in field.select_options.all()
            ]
        if result["type"] == "link_row":
            result["multiple"] = field.link_row_multiple_relationships
            result["linkTable"] = key_by_table.get(field.link_row_table_id)
        if hasattr(field, "date_include_time"):
            result["includeTime"] = field.date_include_time
        if hasattr(field, "number_decimal_places"):
            result["decimals"] = field.number_decimal_places
        return result

    def _approval(
        self, user: AbstractUser, view: HtmlPageView, access: PageAppAccess
    ) -> dict:
        page_app = access.page_app
        requested = page_app.requested_manifest
        approved = page_app.approved_manifest
        allowed = tables_by_identity(approved)
        asked = _asked_tables(view, requested)
        described = [
            self._approval_table(
                user,
                item,
                allowed.get((item.entry["key"], item.entry["table_id"])),
            )
            for item in asked
        ]

        document_changed = (
            approved is not None and page_app.approved_digest != view_digest(view)
        )
        waiting = asks_for_more(requested, approved)
        if not requested["tables"]:
            status = "nothing_asked"
        elif approved is None:
            status = "waiting"
        elif page_app.approved_by is None or access.reason == "not_approved":
            status = "approver_gone"
        elif document_changed:
            status = "document_changed"
        elif waiting:
            status = "asks_for_more"
        else:
            status = "approved"
        missing = any(table["missing"] for table in described)
        can_approve = can_change_page(user, view) and bool(described) and not missing
        return {
            "status": status,
            # To be sent back with an approval. Only for who can give one: it is
            # made of names somebody else may not see.
            "request_digest": (
                _request_digest(view, page_app, asked) if can_approve else None
            ),
            "requested_version": page_app.requested_version,
            "requested_by": _name(page_app.requested_by),
            "requested_at": page_app.requested_at,
            "requested_via": page_app.requested_via,
            "approved_version": page_app.approved_version,
            "approved_by": _name(page_app.approved_by),
            "approved_at": page_app.approved_at,
            "is_new": approved is None,
            "external_resources": view.allow_external_resources,
            "tables": described,
            "can_approve": can_approve,
            "can_withdraw": approved is not None,
        }

    def _approval_table(
        self,
        user: AbstractUser,
        item: AskedTable,
        before: Optional[dict],
    ) -> dict:
        """One table in plain terms. Names of what this person cannot see
        themselves are not given; they are counted."""

        entry, table = item.entry, item.table
        person = person_access(user, table) if table else None
        rights = [
            {
                "right": right,
                "is_new": before is None or right not in before["rights"],
            }
            for right in RIGHTS
            if right in entry["rights"]
        ]
        result = {
            "key": entry["key"],
            "name": table.name if person and person.rights else None,
            "is_new": before is None,
            "rights": rights,
            "every_field": entry["fields"] is None,
            "fields": [],
            "hidden_fields": 0,
            "protected_fields": 0,
            "missing": True,
        }
        if not person or not person.rights:
            return result

        wanted = set(item.fields)
        shown = wanted & person.visible
        result.update(
            fields=[
                {
                    "id": field.id,
                    "name": field.name,
                    "is_new": before is None or field.id not in before["fields"],
                }
                for field in sorted(
                    (item.fields[field_id] for field_id in shown),
                    key=lambda field: (not field.primary, field.order, field.id),
                )
            ],
            hidden_fields=len(wanted - shown),
            protected_fields=item.protected,
            missing=not wanted or lacks(user, table, entry["rights"], wanted),
        )
        return result


def _forget_approval(page_app: PageApp) -> None:
    page_app.approved_manifest = None
    page_app.approved_version = None
    page_app.approved_by = None
    page_app.approved_at = None
    page_app.approved_digest = ""


def _name(user: Optional[AbstractUser]) -> Optional[str]:
    return user.first_name if user else None


def app_status(user: AbstractUser, view: HtmlPageView) -> Optional[dict]:
    """The short form an assistant gets back after asking."""

    page_app = get_page_app(view)
    if page_app is None:
        return None
    access = PageAppAccess(view, user)
    waiting = asks_for_more(page_app.requested_manifest, page_app.approved_manifest)
    needs_approval = bool(page_app.requested_manifest["tables"]) and (
        waiting or access.reason in ("not_approved", "changed")
    )
    return {
        "requested": page_app.requested_manifest,
        "approved": page_app.approved_manifest,
        "needs_approval": needs_approval,
        "next_step": (
            "A person has to open the page in Jadawel and approve it there; no tool "
            "can. Until then the new rights do not work."
            if needs_approval
            else None
        ),
    }
