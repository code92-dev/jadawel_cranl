"""Workspace-scoped operations behind the page-view MCP tools.

Every write goes through an action type or the artifact boundary rather than the ORM,
so the normal create/update permission checks run, the usual signals fire and the
change can be undone — an MCP client
gets exactly the authority the user behind the endpoint already has, no more.
"""

from typing import Any, Optional

from django.contrib.auth.models import AbstractUser
from django.db import transaction
from django.db.models.functions import Length

from arabase.labib.models import LabibConnection
from arabase.mcp.page.contract import RUNTIME_CONTRACT
from arabase.mcp.page.kit_guide import KIT_GUIDE
from arabase.mcp.page.looks import get_look
from arabase.mcp.protection.artifact_boundary import (
    artifact_status_for_view,
    page_feed_field_ids,
    protected_output_for_view,
    request_scope,
    view_query_uses_protected_fields,
)
from arabase.mcp.protection.artifact_commands import (
    has_live_page_approval,
    submit_mcp_page_change,
)
from arabase.mcp.protection.egress import mask_table_rows
from arabase.mcp.protection.policy_state import get_mcp_protection_policy_state
from arabase.mcp.undo.actions import UpdateMcpPageViewActionType
from arabase.mcp.undo.exceptions import UndoRefusal
from arabase.mcp.undo.session import (
    mark_mcp_call_changed,
    mark_mcp_call_not_undoable,
    mark_mcp_call_unchanged,
)
from arabase.table_access.hidden_fields import may_know_public_link
from arabase.views.app.exceptions import InvalidPageAppManifest
from arabase.views.app.handler import PageAppHandler, app_status, page_url
from arabase.views.exceptions import HtmlPageViewDoesNotExist
from arabase.views.handler import HtmlPageRevisionHandler
from arabase.views.models import HtmlPageView
from arabase.views.view_types import HtmlPageViewType
from jadawel.contrib.database.api.rows.serializers import serialize_rows_for_response
from jadawel.contrib.database.api.views.utils import (
    get_additional_hidden_field_ids,
    get_visible_field_ids,
)
from jadawel.contrib.database.mcp.services import get_table
from jadawel.contrib.database.views.actions import (
    CreateViewActionType,
    UpdateViewActionType,
)
from jadawel.contrib.database.views.exceptions import ViewDoesNotExist
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.exceptions import PermissionException
from jadawel.core.models import Workspace

# Enough rows for the model to see the real shape of the data — nulls, select
# option objects, link arrays — without spending its context on a data dump.
SAMPLE_ROW_COUNT = 5

# The most pages of a workspace that are listed at once, the last changed first.
WORKSPACE_PAGES_LIMIT = 200


def _get_page_view(
    user: AbstractUser, workspace: Workspace, view_id: int
) -> HtmlPageView:
    """
    :raises HtmlPageViewDoesNotExist: if the view is missing, is not a page view,
        or belongs to a workspace this endpoint does not cover.
    """

    try:
        view = ViewHandler().get_view_as_user(user, view_id, HtmlPageView)
    except (ViewDoesNotExist, PermissionException) as exc:
        # Deliberately the same answer either way: telling an MCP client that a
        # view exists but is off-limits leaks the id space of other workspaces.
        raise HtmlPageViewDoesNotExist(
            f"Page view {view_id} does not exist or is not accessible."
        ) from exc

    # An MCP endpoint is bound to one workspace. `get_view_as_user` only asks
    # whether the user may read the view, and a user is usually in several
    # workspaces, so without this check one endpoint would reach all of them.
    if view.table.database.workspace_id != workspace.id:
        raise HtmlPageViewDoesNotExist(
            f"Page view {view_id} is not in this endpoint's workspace."
        )

    return view


def _view_summary(
    user: AbstractUser, view: HtmlPageView, html_length: Optional[int] = None
) -> dict:
    is_public = view.public and may_know_public_link(user, view.table)
    return {
        "view_id": view.id,
        "name": view.name,
        "url": page_url(view),
        "table_id": view.table_id,
        "is_public": is_public,
        "public_slug": view.slug if is_public else None,
        "has_password": view.public_view_has_password,
        "html_bytes": len(view.html) if html_length is None else html_length,
        "allow_external_resources": view.allow_external_resources,
        "row_limit": view.row_limit,
    }


def list_page_views(
    user: AbstractUser, workspace: Workspace, table_id: Optional[int] = None
) -> list[dict]:
    """The pages of a table, or without one, those of the whole workspace."""

    if table_id is None:
        return _list_workspace_page_views(user, workspace)
    table = get_table(user, workspace, table_id)
    views = HtmlPageView.objects.filter(table=table, trashed=False).order_by(
        "order", "id"
    )
    return [_view_summary(user, view) for view in views]


def _list_workspace_page_views(user: AbstractUser, workspace: Workspace) -> list[dict]:
    """Every page the user may see here, the last changed first, each with where it
    is. The documents themselves stay in the database: only their size is asked."""

    views = ViewHandler().list_workspace_views(
        user,
        workspace,
        filters=False,
        sortings=False,
        decorations=False,
        group_bys=False,
        specific=False,
        base_queryset=HtmlPageView.objects.filter(
            trashed=False, table__trashed=False, table__database__trashed=False
        ),
    )
    views = (
        views.defer("html")
        .annotate(html_length=Length("html"))
        .order_by("-updated_on", "-id")
    )
    return [
        {
            **_view_summary(user, view, view.html_length),
            "table_name": view.table.name,
            "database_name": view.table.database.name,
            "updated_on": view.updated_on.isoformat(),
        }
        for view in views[:WORKSPACE_PAGES_LIMIT]
    ]


def _submit_page_change(
    user: AbstractUser,
    endpoint,
    view: HtmlPageView,
    html: str,
    protected_field_ids: Optional[list[int]],
    audience: str,
    pending_view_values: Optional[dict[str, Any]] = None,
    restoring: bool = False,
) -> dict:
    """
    Route an MCP page write through the artifact boundary and merge the view
    summary over its result. The summary is read after the submit, so it shows
    the view as the submit left it.

    A page that was published can be undone. A draft leaves the page alone and waits
    for the user, and publishing over an approved page revoked that approval, which
    only the user can give again.
    """

    had_approval = has_live_page_approval(view)
    previous_html = view.html
    previous_values = {key: getattr(view, key) for key in (pending_view_values or {})}
    submit = submit_mcp_page_change(
        user=user,
        endpoint=endpoint,
        view=view,
        html=html,
        protected_field_ids=protected_field_ids or [],
        audience=audience,
        pending_view_values=pending_view_values,
        restoring=restoring,
    )
    if had_approval or submit["status"] != "published":
        mark_mcp_call_not_undoable(UndoRefusal.NEEDS_APPROVAL)
    else:
        UpdateMcpPageViewActionType.do(
            user, endpoint, view, previous_html, previous_values
        )
    return {**submit, **_view_summary(user, view)}


def _with_app(
    user: AbstractUser,
    view: HtmlPageView,
    result: dict,
    app: Optional[dict],
    endpoint,
) -> dict:
    """Store what the page asks for, and tell the assistant where that stands.

    A malformed request is reported in the result: an MCP error carries no text,
    and the sentence only repeats what the caller sent.
    """

    view = HtmlPageView.objects.get(id=view.id)
    if app is not None:
        try:
            PageAppHandler().request(user, view, app, via="mcp")
            # Undo doesn't cover the request itself, so a call that changed nothing
            # else must not look like one that did nothing.
            mark_mcp_call_changed()
        except InvalidPageAppManifest as exc:
            result["app_error"] = str(exc)
    if LabibConnection.objects.filter(endpoint_id=endpoint.id).exists():
        PageAppHandler().approve_for_owner(user, view)
    status = app_status(user, view)
    if status is not None:
        result["app"] = status
    return result


def get_page_view(
    user: AbstractUser,
    workspace: Workspace,
    view_id: int,
    include_rows: bool = True,
    *,
    endpoint,
    look: str | None = None,
) -> dict:
    view = _get_page_view(user, workspace, view_id)
    view_type = HtmlPageViewType()

    # Hidden from this user, on top of what the view itself hides.
    hidden_field_ids = get_additional_hidden_field_ids(user, view.table)
    visible_field_options = view_type.get_visible_field_options_in_order(view)
    fields = [
        {
            "id": field_option.field.id,
            "name": field_option.field.name,
            "type": field_option.field.get_type().type,
            "order": field_option.order,
        }
        for field_option in visible_field_options.select_related("field")
        if field_option.field_id not in hidden_field_ids
    ]

    # Only this pre-read block shares one artifact memo.  The sample read,
    # its masking and the post-read projection below all run after the
    # scope has exited, so they recompute from fresh state.
    with request_scope():
        artifact_status = artifact_status_for_view(view)
        # A protected MCP read may describe the template and schema, but
        # must never hand the model raw HTML or an unmasked row sample.  The
        # page runtime has a separate approval boundary for materialization.
        try:
            protected_output = bool(protected_output_for_view(view, endpoint))
            protected_query_dependency = view_query_uses_protected_fields(
                view, endpoint
            )
        except Exception:
            protected_output = True
            protected_query_dependency = True

    result: dict[str, Any] = {
        **_view_summary(user, view),
        "html": None if protected_output else view.html,
        "fields": fields,
        "runtime_contract": RUNTIME_CONTRACT + KIT_GUIDE,
        "artifact": artifact_status,
        "app": app_status(user, view),
    }
    if look:
        result["look"] = get_look(look)

    if include_rows and protected_query_dependency:
        # Do not execute the view queryset at all: even a masked sample or
        # count would disclose protected membership/order through this page.
        result["row_count"] = None
        result["row_sample"] = []
        return result

    if include_rows:
        model = view.table.get_model()
        visible_field_ids = get_visible_field_ids(model, hidden_field_ids)
        queryset = ViewHandler().get_queryset(
            user, view, model=model, only_sort_by_field_ids=visible_field_ids
        )
        row_sample = list(
            serialize_rows_for_response(
                list(queryset[:SAMPLE_ROW_COUNT]),
                model,
                user_field_names=True,
                field_ids=visible_field_ids,
            )
        )
        # The MCP sample follows the same final egress gateway as row
        # tools.  For a protected artifact, an approval is not needed to
        # show the model a schema/sample; protected cells remain tokens.
        policy = get_mcp_protection_policy_state(endpoint)
        row_sample = mask_table_rows(
            endpoint,
            view.table_id,
            {"results": row_sample},
            policy,
        )["results"]
        try:
            allowed_ids = page_feed_field_ids(view, audience="authenticated", user=user)
        except Exception:
            # A pending/revoked artifact is still inspectable by the MCP
            # author as safe metadata and masked sample data; materialized
            # page feeds remain blocked until approval.
            allowed_ids = None
        if allowed_ids is not None:
            allowed_names = {
                field.name for field in view.table.field_set.filter(id__in=allowed_ids)
            }
            row_sample = [
                {
                    key: value
                    for key, value in row.items()
                    if key in {"id", "order"} or key in allowed_names
                }
                for row in row_sample
            ]
        result["row_count"] = queryset.count()
        result["row_sample"] = row_sample

    return result


@transaction.atomic
def create_page_view(
    user: AbstractUser,
    workspace: Workspace,
    table_id: int,
    name: str,
    html: Optional[str] = None,
    *,
    endpoint,
    protected_field_ids: Optional[list[int]] = None,
    audience: str = "authenticated",
    app: Optional[dict] = None,
) -> dict:
    table = get_table(user, workspace, table_id)
    view = CreateViewActionType.do(
        user,
        table,
        HtmlPageViewType.type,
        name=name,
        html="",
    )
    result = _view_summary(user, view)
    if html is not None:
        result = _submit_page_change(
            user, endpoint, view, html, protected_field_ids, audience
        )
    return _with_app(user, view, result, app, endpoint)


@transaction.atomic
def update_page_view(
    user: AbstractUser,
    workspace: Workspace,
    view_id: int,
    html: Optional[str] = None,
    name: Optional[str] = None,
    allow_external_resources: Optional[bool] = None,
    row_limit: Optional[int] = None,
    *,
    endpoint,
    protected_field_ids: Optional[list[int]] = None,
    audience: str = "authenticated",
    app: Optional[dict] = None,
) -> dict:
    view = _get_page_view(user, workspace, view_id)
    result = _update_page_values(
        user,
        view,
        html,
        name,
        allow_external_resources,
        row_limit,
        endpoint=endpoint,
        protected_field_ids=protected_field_ids,
        audience=audience,
    )
    # Also without a new request: new HTML can stop an approved page.
    return _with_app(user, view, result, app, endpoint)


def _update_page_values(
    user: AbstractUser,
    view: HtmlPageView,
    html: Optional[str],
    name: Optional[str],
    allow_external_resources: Optional[bool],
    row_limit: Optional[int],
    *,
    endpoint,
    protected_field_ids: Optional[list[int]],
    audience: str,
) -> dict:
    values: dict[str, Any] = {}
    if html is not None:
        values["html"] = html
    if name is not None:
        values["name"] = name
    if allow_external_resources is not None:
        values["allow_external_resources"] = allow_external_resources
    if row_limit is not None:
        values["row_limit"] = row_limit

    if not values:
        mark_mcp_call_unchanged()
        return _view_summary(user, view)

    if html is not None:
        return _submit_page_change(
            user,
            endpoint,
            view,
            html,
            protected_field_ids,
            audience,
            pending_view_values={
                key: value for key, value in values.items() if key != "html"
            },
        )

    PageAppHandler().carry_approval(user, view, values)
    return _view_summary(user, UpdateViewActionType.do(user, view, **values))


def list_page_revisions(
    user: AbstractUser, workspace: Workspace, view_id: int
) -> list[dict]:
    view = _get_page_view(user, workspace, view_id)
    return [
        {
            "revision_id": revision.id,
            "created_on": revision.created_on.isoformat(),
            "created_by": (
                revision.created_by.first_name if revision.created_by else None
            ),
            "html_bytes": len(revision.html),
        }
        for revision in view.revisions.all()
    ]


@transaction.atomic
def restore_page_revision(
    user: AbstractUser,
    workspace: Workspace,
    view_id: int,
    revision_id: int,
    *,
    endpoint,
    protected_field_ids: Optional[list[int]] = None,
    audience: str = "authenticated",
) -> dict:
    view = _get_page_view(user, workspace, view_id)
    handler = HtmlPageRevisionHandler()
    revision = handler.get_revision(view, revision_id)

    result = _submit_page_change(
        user,
        endpoint,
        view,
        revision.html,
        protected_field_ids,
        audience,
        restoring=True,
    )
    # What that version asked for is asked for again, like any other request.
    return _with_app(user, view, result, revision.app_manifest, endpoint)
