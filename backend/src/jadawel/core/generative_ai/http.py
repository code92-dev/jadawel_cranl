"""
HTTP clients for AI providers whose URL was chosen by a workspace member. They resolve
the host themselves, check every address and connect to a checked one, so neither a
changing DNS answer nor a redirect can point a request at the internal network.
"""

import socket
import typing
from ipaddress import ip_address

from django.conf import settings

import anyio
import httpcore
import httpx

# The provider SDKs apply their request timeout to every phase, which would also let a
# connection attempt wait that long.
AI_PROVIDER_CONNECT_TIMEOUT = 10
# The OpenAI SDK's own timeout and connection limits.
AI_PROVIDER_TIMEOUT = 600
AI_PROVIDER_LIMITS = httpx.Limits(
    max_connections=1000, max_keepalive_connections=100, keepalive_expiry=5
)


class UnsafeAIProviderAddress(httpx.ConnectError):
    """The host of the AI provider resolves to an address that must not be reached."""

    def __init__(self) -> None:
        # Never the resolved addresses: they would tell what an internal name resolves
        # to.
        super().__init__(
            "The URL of the AI provider points to a private address, which this "
            "instance does not allow."
        )


def allows_private_ai_provider_addresses() -> bool:
    """
    :return: Whether an AI provider URL chosen by a workspace member may point to an
        address of the internal network.
    """

    return settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS is True


def _resolve_public_addresses(host: str, port: int) -> list[str]:
    """
    :param host: The host to connect to.
    :param port: The port to connect to.
    :return: The addresses of the host.
    :raises UnsafeAIProviderAddress: If any of them is of the internal network.
    :raises httpcore.ConnectError: If the host doesn't resolve.
    """

    # The integrations app depends on core, so it can't be imported at the top.
    from jadawel.contrib.integrations.utils import get_address_validator

    try:
        records = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise httpcore.ConnectError("The host of the AI provider was not found.") from (
            exc
        )

    addresses = list(dict.fromkeys(record[4][0] for record in records))
    validator = get_address_validator()
    for address in addresses:
        if not validator.is_ip_allowed(ip_address(address)):
            raise UnsafeAIProviderAddress()
    return addresses


def _cap_connect_timeout(timeout: float | None) -> float:
    if timeout is None:
        return AI_PROVIDER_CONNECT_TIMEOUT
    return min(timeout, AI_PROVIDER_CONNECT_TIMEOUT)


class _PublicAddressAsyncBackend(httpcore.AsyncNetworkBackend):
    """
    Connects to a checked address. TLS still verifies the certificate against the
    original hostname, which httpcore passes separately when it starts TLS.
    """

    def __init__(self) -> None:
        self._backend = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Iterable | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await anyio.to_thread.run_sync(
            _resolve_public_addresses, host, port
        )
        error: Exception | None = None
        for address in addresses:
            try:
                return await self._backend.connect_tcp(
                    address,
                    port,
                    timeout=_cap_connect_timeout(timeout),
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        raise httpcore.ConnectError("Could not connect to the AI provider.") from error

    async def connect_unix_socket(self, *args, **kwargs):
        raise UnsafeAIProviderAddress()

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class _PublicAddressBackend(httpcore.NetworkBackend):
    """The synchronous `_PublicAddressAsyncBackend`."""

    def __init__(self) -> None:
        self._backend = httpcore.SyncBackend()

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: typing.Iterable | None = None,
    ) -> httpcore.NetworkStream:
        error: Exception | None = None
        for address in _resolve_public_addresses(host, port):
            try:
                return self._backend.connect_tcp(
                    address,
                    port,
                    timeout=_cap_connect_timeout(timeout),
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
        raise httpcore.ConnectError("Could not connect to the AI provider.") from error

    def connect_unix_socket(self, *args, **kwargs):
        raise UnsafeAIProviderAddress()

    def sleep(self, seconds: float) -> None:
        self._backend.sleep(seconds)


def _pool_options() -> dict[str, typing.Any]:
    """The options httpx builds its connection pool with."""

    return {
        "ssl_context": httpx.create_ssl_context(trust_env=False),
        "max_connections": AI_PROVIDER_LIMITS.max_connections,
        "max_keepalive_connections": AI_PROVIDER_LIMITS.max_keepalive_connections,
        "keepalive_expiry": AI_PROVIDER_LIMITS.keepalive_expiry,
    }


class _PublicAddressAsyncTransport(httpx.AsyncHTTPTransport):
    def __init__(self) -> None:
        # The parent only wraps a pool, and has no option for its network backend.
        self._pool = httpcore.AsyncConnectionPool(
            network_backend=_PublicAddressAsyncBackend(), **_pool_options()
        )


class _PublicAddressTransport(httpx.HTTPTransport):
    def __init__(self) -> None:
        self._pool = httpcore.ConnectionPool(
            network_backend=_PublicAddressBackend(), **_pool_options()
        )


def _client_options() -> dict[str, typing.Any]:
    # A proxy of the environment would connect to the host on its own, unchecked.
    return {
        "timeout": httpx.Timeout(
            AI_PROVIDER_TIMEOUT, connect=AI_PROVIDER_CONNECT_TIMEOUT
        ),
        "follow_redirects": False,
        "trust_env": False,
    }


def create_public_address_async_client() -> httpx.AsyncClient:
    """
    :return: A client that never reaches the internal network, ignores the proxy
        environment variables and doesn't follow redirects.
    """

    return httpx.AsyncClient(
        transport=_PublicAddressAsyncTransport(), **_client_options()
    )


def create_public_address_client() -> httpx.Client:
    """The synchronous `create_public_address_async_client`."""

    return httpx.Client(transport=_PublicAddressTransport(), **_client_options())
