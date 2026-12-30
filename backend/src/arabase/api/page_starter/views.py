from django.db import transaction

from drf_spectacular.openapi import OpenApiParameter, OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.status import HTTP_400_BAD_REQUEST
from rest_framework.views import APIView

from arabase.page_starter.service import PageNotEmpty, create_page_starter
from jadawel.api.decorators import map_exceptions, validate_body
from jadawel.api.errors import ERROR_USER_NOT_IN_GROUP
from jadawel.api.schemas import get_error_schema
from jadawel.contrib.database.api.tables.serializers import TableSerializer
from jadawel.contrib.database.api.views.errors import ERROR_VIEW_DOES_NOT_EXIST
from jadawel.contrib.database.views.exceptions import ViewDoesNotExist
from jadawel.core.exceptions import UserNotInWorkspace

ERROR_PAGE_NOT_EMPTY = (
    "ERROR_PAGE_NOT_EMPTY",
    HTTP_400_BAD_REQUEST,
    "This page already has content. Start from an empty page.",
)


class PageStarterSerializer(serializers.Serializer):
    language = serializers.CharField(
        max_length=10,
        default="ar",
        help_text="`ar` for Arabic tables and fields; anything else gives English.",
    )


class PageStarterView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="view_id",
                location=OpenApiParameter.PATH,
                type=OpenApiTypes.INT,
                description="The empty page view to fill.",
            )
        ],
        tags=["Database table page view"],
        operation_id="create_page_starter",
        description=(
            "Fills an empty page with the example app for customers and invoices, "
            "and creates its two tables with sample rows in the same database. "
            "The app can read or save nothing until a person approves it."
        ),
        request=PageStarterSerializer,
        responses={
            200: TableSerializer(many=True),
            400: get_error_schema(["ERROR_USER_NOT_IN_GROUP", "ERROR_PAGE_NOT_EMPTY"]),
            404: get_error_schema(["ERROR_VIEW_DOES_NOT_EXIST"]),
        },
    )
    @map_exceptions(
        {
            ViewDoesNotExist: ERROR_VIEW_DOES_NOT_EXIST,
            UserNotInWorkspace: ERROR_USER_NOT_IN_GROUP,
            PageNotEmpty: ERROR_PAGE_NOT_EMPTY,
        }
    )
    @validate_body(PageStarterSerializer, return_validated=True)
    @transaction.atomic
    def post(self, request: Request, view_id: int, data: dict) -> Response:
        tables = create_page_starter(request.user, view_id, data["language"])
        return Response(TableSerializer(tables, many=True).data)
