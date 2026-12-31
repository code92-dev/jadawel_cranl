"""Signing in with a Labib account. docs/LABIB_ACCOUNT.md."""

from django.conf import settings

from drf_spectacular.utils import extend_schema
from oauth2_provider.exceptions import OAuthToolkitError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from arabase.api.labib.errors import (
    ERROR_LABIB_ACCOUNT_UNAVAILABLE,
    ERROR_LABIB_NEEDS_CONSENT,
    ERROR_LABIB_PASS_INVALID,
)
from arabase.api.labib.serializers import (
    LabibEnteredSerializer,
    LabibEnterSerializer,
    LabibInfoSerializer,
)
from arabase.api.mcp_oauth.errors import ERROR_MCP_CONSENT_IMPERSONATED
from arabase.labib.exceptions import (
    LabibAccountUnavailable,
    LabibNeedsConsent,
    LabibPassInvalid,
)
from arabase.labib.handler import enter
from arabase.labib.passes import is_enabled, read_pass
from jadawel.api.decorators import map_exceptions, validate_body
from jadawel.api.schemas import get_error_schema
from jadawel.api.sessions import set_user_session_data_from_request
from jadawel.api.user.serializers import get_all_user_data_serialized
from jadawel.core.action.registries import action_type_registry
from jadawel.core.mcp.oauth.throttling import MCPOAuthConsentRateThrottle
from jadawel.core.models import Settings
from jadawel.core.user.actions import SignInUserActionType
from jadawel.core.user.utils import (
    generate_session_tokens_for_user,
    is_user_impersonated,
)


class Impersonated(Exception):
    """A staff member is signed in as the person."""


def _session(request, user) -> dict:
    """What signing in with a password answers, for a person Labib vouched for."""

    data = generate_session_tokens_for_user(
        user,
        include_refresh_token=True,
        verified_email_claim=Settings.EmailVerificationOptions.ENFORCED,
    )
    data.update(**get_all_user_data_serialized(user, request))
    set_user_session_data_from_request(user, request)
    action_type_registry.get(SignInUserActionType.type).do(user)
    return data


class LabibView(APIView):
    permission_classes = (AllowAny,)

    def get_throttles(self):
        return (
            [*super().get_throttles(), MCPOAuthConsentRateThrottle()]
            if self.request.method == "POST"
            else super().get_throttles()
        )

    @extend_schema(
        tags=["Arabase Labib"],
        operation_id="get_labib_sign_in",
        description="Whether people can sign in with their Labib account.",
        responses={200: LabibInfoSerializer},
    )
    def get(self, request):
        url = f"{settings.LABIB_URL}/jadawel" if is_enabled() else None
        return Response(LabibInfoSerializer({"sign_in_url": url}).data)

    @extend_schema(
        tags=["Arabase Labib"],
        operation_id="enter_with_labib",
        description=(
            "Signs a person in with a pass from Labib, making their account when "
            "there is none, and connects Labib when its sign-in request is sent along."
        ),
        request=LabibEnterSerializer,
        responses={
            200: LabibEnteredSerializer,
            400: get_error_schema(["ERROR_LABIB_PASS_INVALID"]),
            403: get_error_schema(
                ["ERROR_LABIB_ACCOUNT_UNAVAILABLE", "ERROR_MCP_CONSENT_IMPERSONATED"]
            ),
            409: get_error_schema(["ERROR_LABIB_NEEDS_CONSENT"]),
        },
    )
    @map_exceptions(
        {
            LabibPassInvalid: ERROR_LABIB_PASS_INVALID,
            LabibAccountUnavailable: ERROR_LABIB_ACCOUNT_UNAVAILABLE,
            LabibNeedsConsent: ERROR_LABIB_NEEDS_CONSENT,
            Impersonated: ERROR_MCP_CONSENT_IMPERSONATED,
        }
    )
    @validate_body(LabibEnterSerializer)
    def post(self, request, data):
        current = request.user if request.user.is_authenticated else None
        if current is not None and is_user_impersonated(current):
            raise Impersonated()
        labib = read_pass(data["labib_pass"])
        try:
            found, redirect_url = enter(
                request, labib, current, data["switch"], data.get("query")
            )
        except OAuthToolkitError as error:
            return Response(
                {
                    "error": error.oauthlib_error.error,
                    "detail": error.oauthlib_error.description,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        user = found.user
        response = Response(
            LabibEnteredSerializer(
                {
                    "ask": found.ask,
                    "email": user.email if user else found.email,
                    "session": (
                        _session(request, user) if user and user != current else None
                    ),
                    "redirect_url": redirect_url,
                }
            ).data
        )
        # It can carry a session and an authorization code.
        response["Cache-Control"] = "no-store"
        return response
