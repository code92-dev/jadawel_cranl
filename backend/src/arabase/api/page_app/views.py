"""An interactive page's settings, approval and rows, under ``/api/arabase/pages/``.

For signed-in people only: a public link has no part in this. The page itself never
calls these. Jadawel does, for the person in front of it, after the page asked by
message (``HtmlPageView.vue``).
"""

from functools import wraps
from typing import Callable

from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import (
    CharField,
    IntegerField,
    JSONField,
    ListField,
    Serializer,
)
from rest_framework.views import APIView

from arabase.api.html_page.errors import ERROR_HTML_PAGE_DOES_NOT_EXIST
from arabase.views.app.access import PageAppAccess
from arabase.views.app.constants import READ_RATE, WRITE_RATE
from arabase.views.app.exceptions import PageAppApprovalRefused, PageAppError
from arabase.views.app.handler import PageAppHandler
from arabase.views.app.rows import PageAppRows
from arabase.views.models import HtmlPageView
from jadawel.api.decorators import map_exceptions, validate_body
from jadawel.api.errors import ERROR_USER_NOT_IN_GROUP
from jadawel.contrib.database.views.exceptions import ViewDoesNotExist
from jadawel.contrib.database.views.handler import ViewHandler
from jadawel.core.db import atomic_with_retry_on_deadlock
from jadawel.core.exceptions import UserNotInWorkspace
from jadawel.throttling.exceptions import RateLimitExceededException
from jadawel.throttling.handler import rate_limit
from jadawel.throttling.types import RateLimit

TAGS = ["Interactive pages"]
STATUS = {
    "not_allowed": 403,
    "not_approved": 403,
    "conflict": 409,
    "invalid": 400,
    "rate_limited": 429,
    "failed": 500,
}

ERRORS = {
    UserNotInWorkspace: ERROR_USER_NOT_IN_GROUP,
    ViewDoesNotExist: ERROR_HTML_PAGE_DOES_NOT_EXIST,
}


class ApproveSerializer(Serializer):
    request_digest = CharField(max_length=64)


class ListRowsSerializer(Serializer):
    search = CharField(required=False, allow_blank=True, trim_whitespace=False)
    filters = ListField(child=JSONField(), required=False)
    sort = ListField(child=JSONField(), required=False)
    page = IntegerField(required=False)
    size = IntegerField(required=False)


class CreateRowSerializer(Serializer):
    values = JSONField()
    request_id = CharField(max_length=64)


class UpdateRowSerializer(CreateRowSerializer):
    version = CharField(max_length=64)


def _error(error: PageAppError) -> Response:
    body = {"code": error.code}
    if error.reason:
        body["reason"] = error.reason
    if error.fields:
        body["fields"] = error.fields
    if error.current:
        body["current"] = error.current
    status = 404 if error.reason == "row_not_found" else STATUS[error.code]
    return Response(body, status=status)


def page_errors(func: Callable) -> Callable:
    """Answer in the page's own error shape. Outside the transaction, so a
    refused save leaves nothing behind."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except PageAppError as error:
            return _error(error)
        except RateLimitExceededException:
            return _error(PageAppError("rate_limited"))

    return wrapper


def _get_view(request: Request, view_id: str) -> HtmlPageView:
    return ViewHandler().get_view_as_user(request.user, int(view_id), HtmlPageView)


def _rows(request: Request, view_id: str) -> PageAppRows:
    view = _get_view(request, view_id)
    return PageAppRows(
        PageAppAccess(view, request.user), request.query_params.get("document")
    )


def _limited(rate: str, kind: str, request: Request, view_id: str) -> None:
    """Counted before any work, and apart for reading and saving."""

    def page_app_call():
        return None

    rate_limit(
        rate=RateLimit.from_string(rate),
        key=f"{kind}:{request.user.id}:{int(view_id)}",
    )(page_app_call)()


class PageAppView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="get_page_app",
        description=(
            "What an interactive page may do for the requesting user, and for whoever "
            "can change the page what it asks for and who approved it."
        ),
    )
    @map_exceptions(ERRORS)
    def get(self, request: Request, view_id: str) -> Response:
        view = _get_view(request, view_id)
        return Response(PageAppHandler().describe(request.user, view))


class PageAppApproveView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="approve_page_app",
        description=(
            "Approves the request that was shown, named by its `request_digest`: the "
            "tables, fields, rights and document. Refused with `changed` when any of "
            "them differs by now. The requesting user must be able to change the page "
            "and hold every right themselves, and be signed in as themselves."
        ),
        request=ApproveSerializer,
    )
    @map_exceptions(ERRORS)
    @validate_body(ApproveSerializer)
    def post(self, request: Request, view_id: str, data: dict) -> Response:
        view = _get_view(request, view_id)
        try:
            PageAppHandler().approve(request.user, view, **data)
        except PageAppApprovalRefused as error:
            return Response(
                {"error": "ERROR_PAGE_APP_NOT_APPROVED", "detail": error.reason},
                status=403 if error.reason == "impersonated" else 409,
            )
        view.refresh_from_db()
        return Response(PageAppHandler().describe(request.user, view))


class PageAppWithdrawView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="withdraw_page_app",
        description="Takes the approval of an interactive page back at once.",
    )
    @map_exceptions(ERRORS)
    def post(self, request: Request, view_id: str) -> Response:
        view = _get_view(request, view_id)
        try:
            PageAppHandler().withdraw(request.user, view)
        except PageAppApprovalRefused as error:
            return Response(
                {"error": "ERROR_PAGE_APP_NOT_WITHDRAWN", "detail": error.reason},
                status=409,
            )
        return Response(PageAppHandler().describe(request.user, view))


class PageAppRowListView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="list_page_app_rows",
        description=(
            "Rows of one of the page's tables, one page of them at a time, always "
            "with the true number of matching rows. A POST because the filters do "
            "not fit an address, and would be logged there."
        ),
        request=ListRowsSerializer,
    )
    @map_exceptions(ERRORS)
    @page_errors
    @validate_body(ListRowsSerializer)
    def post(self, request: Request, view_id: str, key: str, data: dict) -> Response:
        _limited(READ_RATE, "read", request, view_id)
        return Response(_rows(request, view_id).list(key, data))


class PageAppRowsView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="create_page_app_row",
        description=(
            "Creates one row. Repeating a request with the same `request_id` creates "
            "nothing and answers with the row the first one made."
        ),
        request=CreateRowSerializer,
    )
    @map_exceptions(ERRORS)
    @page_errors
    @atomic_with_retry_on_deadlock()
    @validate_body(CreateRowSerializer)
    def post(self, request: Request, view_id: str, key: str, data: dict) -> Response:
        _limited(WRITE_RATE, "write", request, view_id)
        return Response(
            _rows(request, view_id).create(key, data["values"], data["request_id"])
        )


class PageAppRowView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        tags=TAGS,
        operation_id="get_page_app_row",
        description="One row of one of the page's tables.",
    )
    @map_exceptions(ERRORS)
    @page_errors
    def get(self, request: Request, view_id: str, key: str, row_id: str) -> Response:
        _limited(READ_RATE, "read", request, view_id)
        return Response(_rows(request, view_id).get(key, int(row_id)))

    @extend_schema(
        tags=TAGS,
        operation_id="update_page_app_row",
        description=(
            "Changes one row if it is still the `version` that was read; otherwise "
            "answers `conflict` with the row as it is now and writes nothing."
        ),
        request=UpdateRowSerializer,
    )
    @map_exceptions(ERRORS)
    @page_errors
    @atomic_with_retry_on_deadlock()
    @validate_body(UpdateRowSerializer)
    def patch(
        self, request: Request, view_id: str, key: str, row_id: str, data: dict
    ) -> Response:
        _limited(WRITE_RATE, "write", request, view_id)
        return Response(
            _rows(request, view_id).update(
                key, int(row_id), data["values"], data["version"], data["request_id"]
            )
        )
