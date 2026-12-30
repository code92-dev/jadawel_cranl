from django.conf import settings
from django.contrib.auth import get_user_model

from rest_framework import permissions
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import Token

User = get_user_model()


class TwoFactorAccessToken(Token):
    token_type = "2fa"  # nosec
    lifetime = settings.ACCESS_TOKEN_LIFETIME


class Require2faToken(permissions.BasePermission):
    """
    Require that the provided JWT is two factor access token type. The user who
    passed the password check to get that token is set as `request.two_factor_user`.
    """

    def has_permission(self, request, view):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return False

        token_string = auth_header.split(" ")[1]

        try:
            token = TwoFactorAccessToken(token_string)
        except (InvalidToken, TokenError):
            return False

        request.two_factor_user = User.objects.filter(
            **{jwt_settings.USER_ID_FIELD: token.get(jwt_settings.USER_ID_CLAIM)},
            is_active=True,
        ).first()
        return request.two_factor_user is not None
