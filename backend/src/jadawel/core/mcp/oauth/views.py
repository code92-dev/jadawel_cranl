import base64
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.views import View

from oauth2_provider import cimd
from oauth2_provider.exceptions import OAuthToolkitError
from oauth2_provider.views import (
    OAuthProtectedResourceMetadataView,
    RevokeTokenView,
    TokenView,
)
from oauthlib.common import urldecode
from oauthlib.oauth2.rfc6749.errors import InvalidClientIdError

from .authorize import validate_query
from .throttling import (
    MCPOAuthAuthorizeRateThrottle,
    MCPOAuthRevokeRateThrottle,
    MCPOAuthTokenRateThrottle,
    rate_limited,
)
from .tokens import basic_client_id
from .validators import (
    MCP_SCOPE,
    MCPTokenEndpointValidator,
    is_storable_text,
    legacy_resource_key,
)

# The consent page shows its own text for these codes. Re-adding the server
# registers an unknown client again; a rejected CIMD client fails the same way
# every time, so it can't help there.
UNKNOWN_CLIENT_ERROR = "unknown_client"
CLIENT_REJECTED_ERROR = "client_rejected"


def _consent_error_url(request, oauthlib_error) -> str:
    """
    The consent page URL that shows an authorize error. Only an error code is
    sent, which the page maps to its own text, so the URL can't put arbitrary text
    on a Jadawel page.
    """

    error = oauthlib_error.error
    if isinstance(oauthlib_error, InvalidClientIdError):
        # A registered client that was cleaned up keeps sending its stored
        # client_id, and the app only registers again once it's re-added. A CIMD
        # client is fetched every time, so it was refused: its host isn't allowed,
        # CIMD is off, or its document is invalid. The reason is in the server log.
        try:
            is_cimd = cimd.is_cimd_client_id(request.GET.get("client_id", ""))
        except ValueError:
            is_cimd = False
        error = CLIENT_REJECTED_ERROR if is_cimd else UNKNOWN_CLIENT_ERROR
    frontend_url = settings.PUBLIC_WEB_FRONTEND_URL.rstrip("/")
    return f"{frontend_url}/mcp-authorize?{urlencode({'error': error})}"


def _malformed_form(request) -> JsonResponse | None:
    """
    The OAuth error for a form or Basic header the libraries or the database can't
    handle, else None.
    """

    try:
        # The library parses the query string itself, more strictly than Django.
        urldecode(request.META.get("QUERY_STRING", ""))
        ok = all(
            is_storable_text(name) and all(map(is_storable_text, values))
            for name, values in request.POST.lists()
        )
        addresses = [
            value
            for name in ("client_id", "redirect_uri", "resource")
            for value in request.POST.getlist(name)
        ]
        basic = basic_client_id(request)
        if basic is not None:
            ok = ok and is_storable_text(basic)
            addresses.append(basic)
        for address in addresses:
            # Reading the port is what checks it.
            urlparse(address).port
    except ValueError:
        ok = False
    if ok:
        return None
    return JsonResponse(
        {
            "error": "invalid_request",
            "error_description": "The request is malformed.",
        },
        status=400,
    )


class MCPAuthorizeRedirectView(View):
    """
    Validates the authorization request and sends the browser to the Jadawel consent
    page, which handles login (JWT) and posts back to the consent API.
    """

    def get(self, request):
        limited = rate_limited(MCPOAuthAuthorizeRateThrottle(), request, self)
        if limited is not None:
            return limited

        try:
            validate_query(request, request.user, request.META.get("QUERY_STRING", ""))
        except OAuthToolkitError as error:
            # Never redirected to the client: anyone can register any https redirect
            # URI, and nobody has signed in or clicked anything yet, so that would
            # be an open redirect (RFC 9700 4.11.1). Jadawel's consent page shows it.
            return HttpResponseRedirect(
                _consent_error_url(request, error.oauthlib_error)
            )

        # The consent page gets the query as unpadded base64url in its path. SSO
        # sign-in only keeps the path of the page to return to, and the login
        # redirect passes it through encodeURI and the router, which leave base64url
        # characters alone.
        query = request.META.get("QUERY_STRING", "")
        encoded = base64.urlsafe_b64encode(query.encode()).rstrip(b"=").decode()
        frontend_url = settings.PUBLIC_WEB_FRONTEND_URL.rstrip("/")
        return HttpResponseRedirect(f"{frontend_url}/mcp-authorize/{encoded}")


class MCPProtectedResourceMetadataView(OAuthProtectedResourceMetadataView):
    """
    Served for `/mcp` and for the old `/mcp/<key>/sse` URL, each naming itself as
    the resource. Clients accept the `/mcp` document for any URL under it, so the
    old URL gets its own: the client then asks to sign in for it, and the consent
    page offers only that endpoint's tools. Lists only `mcp`: `offline_access` is
    requested from the authorization server and has no meaning for the resource
    itself.
    """

    def get(self, request, *args, resource_path=None, **kwargs):
        # Any other path gets the `/mcp` document, as before old URLs had their own.
        # The old URL keeps the spelling it was asked for, because the client
        # checks the document names the URL it was given.
        resource = f"{settings.MCP_AUTHORIZATION_SERVER_URL}/{resource_path or ''}"
        self.resource = (
            resource
            if legacy_resource_key(resource) is not None
            else settings.MCP_RESOURCE_URL
        )
        return super().get(request, *args, **kwargs)

    def get_resource(self, request):
        return self.resource

    def get_scopes_supported(self):
        return [MCP_SCOPE]


class MCPTokenView(TokenView):
    """
    The library's token endpoint, rate-limited. Only failed calls count: hosted apps
    refresh every user's token from a few IPs.
    """

    validator_class = MCPTokenEndpointValidator

    def post(self, request, *args, **kwargs):
        malformed = _malformed_form(request)
        if malformed is not None:
            return malformed
        throttle = MCPOAuthTokenRateThrottle()
        limited = rate_limited(throttle, request, self)
        if limited is not None:
            return limited
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            throttle.release()
        return response


class MCPRevokeTokenView(RevokeTokenView):
    """
    The library's revocation endpoint, rate-limited. Every call counts, because it
    answers the same whether the token existed or not.
    """

    validator_class = MCPTokenEndpointValidator

    def post(self, request, *args, **kwargs):
        malformed = _malformed_form(request)
        if malformed is not None:
            return malformed
        limited = rate_limited(MCPOAuthRevokeRateThrottle(), request, self)
        if limited is not None:
            return limited
        return super().post(request, *args, **kwargs)
