"""Takes the edit link of a row out of what is sent to somebody who may not have it.

`edit_row_links.py` decides who that is: a workspace viewer, and a table guest for whom
the link would do more than they may. It leaves the field out where a table is read. A data
source of a page or a dashboard, a step of an automation and an AI answer read the same
table as somebody else, or did so yesterday and kept the result. These places don't know
who will look at it, so the link is taken out at the way out: of every answer of the API
(`EditLinkMiddleware`), every realtime message and every result of an assistant's tool.

A link is recognised by its signed token, not by the field it came from, so it is also
found in a text it was copied into. Only links into a workspace where the person has one
of these roles are taken out: anyone else gets everything as it is.
"""

import json
import re
from typing import Any, Dict, Optional, Set

from django.contrib.auth import get_user_model

from arabase.permissions.edit_row_links import is_edit_link_out_of_reach
from arabase.permissions.viewer_role import WORKSPACE_USER_PERMISSION_VIEWER
from arabase.table_access.constants import WORKSPACE_USER_PERMISSION_GUEST
from jadawel.core.cache import local_cache
from jadawel.core.models import WorkspaceUser

FIELD_TYPE = "form_view_edit_row"
RESTRICTED_ROLES = (WORKSPACE_USER_PERMISSION_VIEWER, WORKSPACE_USER_PERMISSION_GUEST)

# The token is the JSON `{"view_slug": …` in base64, or compressed first when that is
# shorter, and a signature of 27 characters.
TOKEN_STARTS = ("eyJ2aWV3X3NsdWci", ".eJ")
# The lengths are bounded so a text made to look like one takes no time.
TOKEN = r"(?:eyJ2aWV3X3NsdWci|\.eJ)[A-Za-z0-9_-]{20,400}\.[A-Za-z0-9_-]{27}"
LINK = re.compile(r"(?:https?://[^\s\"'<>\\]{0,300}?)?(?P<token>" + TOKEN + ")")

REMOVED = object()


def may_hold_edit_links(text: Any) -> bool:
    """A quick look, so what holds none costs nothing. Takes text and bytes."""

    markers = (*TOKEN_STARTS, FIELD_TYPE)
    if isinstance(text, bytes):
        return any(marker.encode() in text for marker in markers)
    return any(marker in text for marker in markers)


class EditLinkFilter:
    """What has to go for one person. It looks everything up once."""

    def __init__(self, user: Any):
        self.user = user
        # A visitor and a user of a published application have no role in a workspace.
        self.workspace_ids: Set[int] = (
            set(
                WorkspaceUser.objects.filter(
                    user_id=user.id, permissions__in=RESTRICTED_ROLES
                ).values_list("workspace_id", flat=True)
            )
            if isinstance(user, get_user_model())
            else set()
        )
        self._forms: Dict[str, bool] = {}
        self._fields: Dict[int, bool] = {}

    def clean(self, value: Any) -> Any:
        """The value without the links, and without the fields that show them."""

        if not self.workspace_ids:
            return value
        cleaned = self._clean(value)
        return None if cleaned is REMOVED else cleaned

    def clean_text(self, text: str) -> str:
        """The same for a text that isn't JSON."""

        if not self.workspace_ids:
            return text
        return LINK.sub(self._replace, text)

    def clean_json(self, text: str) -> str:
        if not self.workspace_ids:
            return text
        try:
            value = json.loads(text)
        except ValueError:
            return self.clean_text(text)
        return json.dumps(self.clean(value), ensure_ascii=False, separators=(",", ":"))

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            if not any(start in value for start in TOKEN_STARTS):
                return value
            cleaned = LINK.sub(self._replace, value)
            # The value of the field itself. It goes together with its name.
            return cleaned if cleaned.strip() or cleaned == value else REMOVED
        if isinstance(value, dict):
            if self._is_hidden_field(value):
                return REMOVED
            cleaned = ((key, self._clean(item)) for key, item in value.items())
            return {key: item for key, item in cleaned if item is not REMOVED}
        if isinstance(value, (list, tuple)):
            cleaned = (self._clean(item) for item in value)
            return [item for item in cleaned if item is not REMOVED]
        return value

    def _replace(self, match: re.Match) -> str:
        return "" if self._is_hidden_token(match["token"]) else match[0]

    def _is_hidden_token(self, token: str) -> bool:
        from jadawel.contrib.database.fields.utils.row_edit import (
            verify_and_decode_edit_token,
        )
        from jadawel.contrib.database.views.models import FormView

        payload = verify_and_decode_edit_token(token)
        slug = payload.get("view_slug") if isinstance(payload, dict) else None
        if slug is None:
            return False
        if slug not in self._forms:
            # A form in the trash can come back, and its links with it.
            form = (
                FormView.objects_and_trash.filter(
                    slug=slug, table__database__workspace_id__in=self.workspace_ids
                )
                .select_related("table__database")
                .first()
            )
            self._forms[slug] = form is not None and is_edit_link_out_of_reach(
                self.user, form.table, form
            )
        return self._forms[slug]

    def _is_hidden_field(self, value: dict) -> bool:
        """
        Whether this describes such a field: as the API does, or as the schema of a
        data source does.
        """

        from jadawel.contrib.database.fields.models import FormViewEditRowField

        if value.get("type") == FIELD_TYPE:
            field_id = value.get("id")
        elif value.get("original_type") == FIELD_TYPE:
            field_id = (value.get("metadata") or {}).get("id")
        else:
            return False
        if not isinstance(field_id, int):
            return False
        if field_id not in self._fields:
            field = (
                FormViewEditRowField.objects_and_trash.filter(
                    id=field_id, table__database__workspace_id__in=self.workspace_ids
                )
                .select_related("table__database", "form_view__table__database")
                .first()
            )
            self._fields[field_id] = field is not None and is_edit_link_out_of_reach(
                self.user, field.table, field.form_view
            )
        return self._fields[field_id]


def without_edit_links(user: Any, value: Any) -> Any:
    """What the person may get of a result that somebody else read, or that is old."""

    return EditLinkFilter(user).clean(value)


def realtime_message_without_edit_links(user: Any, message: str) -> str:
    # There is no request here whose end empties the cache of the roles.
    with local_cache.context():
        return EditLinkFilter(user).clean_json(message)


class EditLinkMiddleware:
    """
    Applies the filter to every answer of the API.

    It has to be the innermost one: Django REST framework signs the person in inside of
    the view, and a middleware further out sets the length of the answer.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.streaming or not may_hold_edit_links(response.content):
            return response

        edit_links = EditLinkFilter(getattr(request, "user", None))
        if edit_links.workspace_ids:
            text = self._decode(response)
            if text is not None:
                is_json = "json" in response.get("Content-Type", "")
                clean = edit_links.clean_json if is_json else edit_links.clean_text
                response.content = clean(text).encode(response.charset)
        return response

    @staticmethod
    def _decode(response) -> Optional[str]:
        try:
            return response.content.decode(response.charset)
        except UnicodeDecodeError:
            # An image or another file.
            return None
