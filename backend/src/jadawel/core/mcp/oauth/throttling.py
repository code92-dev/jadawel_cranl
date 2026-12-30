import time
from math import ceil
from typing import Iterable
from uuid import uuid4

from django.conf import settings
from django.http import JsonResponse

from django_redis import get_redis_connection
from loguru import logger
from rest_framework.throttling import BaseThrottle

from jadawel.api.exceptions import ThrottledAPIException
from jadawel.throttling.types import RateLimit

from .tokens import known_credential

# Checks every rate limit and takes the slot in one step, so parallel requests can't
# all see a free slot before any of them has taken it.
RESERVE_SLOT_LUA_SCRIPT = """
local key = KEYS[1]

local timestamp = tonumber(ARGV[1])
local member = ARGV[2]
local largest_period = tonumber(ARGV[3])

redis.call("zremrangebyscore", key, 0, timestamp - largest_period)

-- The first element tells the caller whether the slot was reserved, the rest
-- are the number of calls counted for every rate limit, in the same order.
local result = {1}
local allowed = true

for index = 4, #ARGV, 2 do
  local period = tonumber(ARGV[index])
  local number_of_calls = tonumber(ARGV[index + 1])
  local count = redis.call("zcount", key, timestamp - period, "+inf")

  result[#result + 1] = count

  if count >= number_of_calls then
    allowed = false
  end
end

if allowed then
  redis.call("zadd", key, timestamp, member)
  redis.call("expire", key, largest_period)
else
  result[1] = 0
end

return result
"""


class MCPOAuthRateThrottle(BaseThrottle):
    """
    Throttles a view on several `RateLimit` rules at once, for example 30 calls per
    minute and 300 per hour. No configured rate limits turns it off. Every allowed
    call takes a slot; `release` gives it back when the call shouldn't count.
    """

    scope: str

    def __init__(self):
        self._wait = None
        self._reserved = None

    @property
    def redis_cli(self):
        return get_redis_connection("default")

    def timer(self) -> float:
        return time.time()

    def get_rate_limits(self) -> Iterable[RateLimit]:
        raise NotImplementedError()

    def get_ident(self, request) -> str:
        """
        The client IP. DRF counts back `NUM_PROXIES` entries in `X-Forwarded-For`, so
        a caller can't get a fresh limit by sending an address of their own.
        """

        return super().get_ident(request)

    def allow_request(self, request, view) -> bool:
        """
        :raises ThrottledAPIException: When one of the rate limits is exceeded.
        """

        rate_limits = tuple(self.get_rate_limits() or ())
        if not rate_limits:
            return True

        cache_key = f"jadawel_rate_limit:{self.scope}:{self.get_ident(request)}"
        now = self.timer()
        member = str(uuid4())
        args = [now, member, max(rate.period_in_seconds for rate in rate_limits)]
        for rate in rate_limits:
            args += [rate.period_in_seconds, rate.number_of_calls]
        redis_cli = self.redis_cli
        reserved, *counts = redis_cli.register_script(RESERVE_SLOT_LUA_SCRIPT)(
            keys=[cache_key], args=args
        )

        if not reserved:
            # Every exceeded rate limit has to accept the call again, so the one
            # that takes the longest determines when it's worth retrying.
            self._wait = max(
                self._seconds_until_free(cache_key, rate, count, now)
                for rate, count in zip(rate_limits, counts)
                if count >= rate.number_of_calls
            )
            logger.warning(
                "Denying {} request on path={} for {} seconds.",
                self.scope,
                request.path,
                self._wait,
            )
            raise ThrottledAPIException(wait=self._wait)

        self._reserved = (cache_key, member)
        return True

    def release(self) -> None:
        """Gives the reserved slot back, so the call doesn't count."""

        if self._reserved is None:
            return
        cache_key, member = self._reserved
        self._reserved = None
        self.redis_cli.zrem(cache_key, member)

    def _seconds_until_free(
        self, cache_key: str, rate: RateLimit, count: int, now: float
    ) -> int:
        """
        How long until `rate` accepts a call again with `count` calls in its window:
        when the `count - number_of_calls + 1` oldest of them leaves the window.
        """

        oldest = self.redis_cli.zrangebyscore(
            cache_key,
            now - rate.period_in_seconds,
            "+inf",
            start=max(0, count - rate.number_of_calls),
            num=1,
            withscores=True,
        )
        if not oldest:
            return rate.period_in_seconds
        return max(1, ceil(oldest[0][1] + rate.period_in_seconds - self.timer()))

    def wait(self) -> int | None:
        return self._wait


class MCPOAuthTokenRateThrottle(MCPOAuthRateThrottle):
    """
    Limits calls to the OAuth token endpoint. A code or refresh token that exists,
    sent for the app it was issued to, is counted by itself and everything else per
    client IP. So the failures of others never stop a valid one, not even when all
    callers seem to have the same IP, as behind a proxy that isn't in
    `JADAWEL_CADDY_TRUSTED_PROXIES`. There is no ceiling over both, because reaching it
    would do just that; looking a token up is one indexed query.
    """

    scope = "mcp_oauth_token"

    def get_ident(self, request) -> str:
        return known_credential(request) or super().get_ident(request)

    def get_rate_limits(self):
        return settings.JADAWEL_MCP_OAUTH_TOKEN_RATE_LIMITS


class MCPOAuthRevokeRateThrottle(MCPOAuthTokenRateThrottle):
    """Limits anonymous token revocations in the same way, with the token limits."""

    scope = "mcp_oauth_revoke"


class MCPOAuthRegistrationRateThrottle(MCPOAuthRateThrottle):
    """Limits anonymous client registrations per client IP."""

    scope = "mcp_oauth_registration"

    def get_rate_limits(self):
        return settings.JADAWEL_MCP_OAUTH_REGISTRATION_RATE_LIMITS


class MCPOAuthAuthorizeRateThrottle(MCPOAuthRateThrottle):
    """
    Limits anonymous authorization requests per client IP. Each one can fetch a
    CIMD client's metadata document and store the client.
    """

    scope = "mcp_oauth_authorize"

    def get_rate_limits(self):
        return settings.JADAWEL_MCP_OAUTH_AUTHORIZE_RATE_LIMITS


class MCPOAuthConsentRateThrottle(MCPOAuthAuthorizeRateThrottle):
    """
    Limits the consent API per user, with the authorize limits. Like an authorize
    request, each call can fetch a CIMD client's metadata document and store the
    client, and the per-IP authorize limit doesn't cover it.
    """

    scope = "mcp_oauth_consent"

    def get_ident(self, request) -> str:
        user = request.user
        if user.is_authenticated:
            return f"user:{user.id}"
        return super().get_ident(request)


def rate_limited(throttle, request, view) -> JsonResponse | None:
    """
    The OAuth `slow_down` response when `throttle` refuses the request, else None.
    """

    try:
        throttle.allow_request(request, view)
    except ThrottledAPIException:
        response = JsonResponse(
            {"error": "slow_down", "error_description": "Too many requests."},
            status=429,
        )
        response["Retry-After"] = str(throttle.wait())
        return response
    return None
