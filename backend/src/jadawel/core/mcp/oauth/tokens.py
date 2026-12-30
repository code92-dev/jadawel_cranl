import hashlib
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.utils import timezone

from oauth2_provider.models import AccessToken, Grant, RefreshToken

from jadawel.core.mcp.models import MCPEndpoint

from .validators import endpoint_id_from_scopes


def known_credential(request) -> str | None:
    """
    A key for the authorization code, refresh token or access token a request to the
    token or revocation endpoint carries, or None when no such credential was issued.
    A used refresh token is still known, so using it again counts against itself.
    """

    code = request.POST.get("code")
    if code and Grant.objects.filter(code=code).exists():
        return f"code:{hashlib.sha256(code.encode()).hexdigest()}"
    for name in ("refresh_token", "token"):
        token = request.POST.get(name)
        if not token:
            continue
        checksum = hashlib.sha256(token.encode()).hexdigest()
        models = (RefreshToken, AccessToken) if name == "token" else (RefreshToken,)
        if any(m.objects.filter(token_checksum=checksum).exists() for m in models):
            return f"token:{checksum}"
    return None


def revoke_endpoint_tokens(endpoint: MCPEndpoint) -> None:
    """
    Deletes every access token, refresh token and unused authorization code bound to
    the given endpoint. That includes the tokens of apps that signed in for the old
    URL of a key endpoint. The scope is matched as a whole space-separated word so
    `endpoint:1` never matches `endpoint:12`.
    """

    pattern = rf"(^| )endpoint:{int(endpoint.id)}( |$)"
    lookup = {"user_id": endpoint.user_id, "scope__regex": pattern}
    Grant.objects.filter(**lookup).delete()
    access_ids = list(AccessToken.objects.filter(**lookup).values_list("id", flat=True))
    RefreshToken.objects.filter(access_token_id__in=access_ids).delete()
    AccessToken.objects.filter(id__in=access_ids).delete()


def revoke_user_tokens(user: AbstractUser) -> None:
    """
    Deletes every OAuth token and authorization code of the user. The grants stay, so
    the apps are listed as signed out until the user signs in from them again.
    """

    Grant.objects.filter(user=user).delete()
    RefreshToken.objects.filter(user=user).delete()
    AccessToken.objects.filter(user=user).delete()


def endpoint_ids_with_live_refresh_token(user: AbstractUser) -> set[int]:
    """
    The ids of the user's grants that still have a usable refresh token. A grant
    without one stays listed, but the app has to sign in again to use it. A
    refresh token is linked to its grant through the newest access token's scope.
    """

    cutoff = timezone.now() - timedelta(
        seconds=settings.MCP_REFRESH_TOKEN_EXPIRE_SECONDS
    )
    scopes = RefreshToken.objects.filter(
        user=user,
        revoked__isnull=True,
        created__gt=cutoff,
        access_token__isnull=False,
    ).values_list("access_token__scope", flat=True)
    return {
        endpoint_id
        for scope in scopes
        if (endpoint_id := endpoint_id_from_scopes(scope.split())) is not None
    }
