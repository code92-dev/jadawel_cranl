import json
import re
import socket
import threading
import time
from unittest.mock import patch

from django.test import override_settings

import pytest
import urllib3
from oauth2_provider.cimd import CIMDError

from jadawel.core.mcp.oauth.cimd import MCPMetadataFetcher

# The fetcher looks up the domains of published apps.
pytestmark = pytest.mark.django_db

CLIENT_ID = "https://client.example/client.json"
DOCUMENT = json.dumps(
    {
        "client_id": CLIENT_ID,
        "redirect_uris": ["https://client.example/cb"],
        "token_endpoint_auth_method": "none",
    }
).encode()
HEAD = (
    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
    b"Content-Length: " + str(len(DOCUMENT)).encode() + b"\r\n\r\n"
)


@pytest.fixture(autouse=True)
def cimd_fetch():
    """Replaces the conftest fixture that stubs the download."""

    yield


class PlainHTTPFetcher(MCPMetadataFetcher):
    """Talks plain HTTP so the test server doesn't need a certificate."""

    def _connection(self, ip, port, hostname, timeout, validator):
        return urllib3.connection.HTTPConnection(host=ip, port=port, timeout=timeout)


def _serve(head_delay, body_delay):
    """
    Serves one response from a local socket, sending the head and then the body a
    byte at a time with the given pause after each byte. Returns the port.
    """

    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def run():
        conn, _ = server.accept()
        try:
            conn.recv(4096)
            for data, delay in ((HEAD, head_delay), (DOCUMENT, body_delay)):
                if not delay:
                    conn.sendall(data)
                    continue
                for index in range(len(data)):
                    conn.sendall(data[index : index + 1])
                    time.sleep(delay)
        except OSError:
            pass
        finally:
            conn.close()
            server.close()

    threading.Thread(target=run, daemon=True).start()
    return server.getsockname()[1]


def _fetch(port, settings):
    settings.OAUTH2_PROVIDER = {
        **settings.OAUTH2_PROVIDER,
        "CIMD_FETCH_TIMEOUT_SECONDS": 1,
    }
    with patch(
        "oauth2_provider.cimd._resolve_and_validate", return_value=["127.0.0.1"]
    ):
        return PlainHTTPFetcher().fetch(f"https://client.example:{port}/client.json")


def test_fetch_reads_the_document(settings):
    port = _serve(head_delay=0, body_delay=0)

    metadata, _ = _fetch(port, settings)

    assert metadata == json.loads(DOCUMENT)


@pytest.mark.parametrize(
    "head_delay,body_delay",
    [(0.05, 0), (0, 0.05)],
    ids=["slow-head", "slow-body"],
)
def test_fetch_stops_at_the_deadline(settings, head_delay, body_delay):
    # Each byte arrives well within the read timeout, so only an overall deadline
    # ends the download.
    port = _serve(head_delay=head_delay, body_delay=body_delay)

    started = time.monotonic()
    with pytest.raises(CIMDError):
        _fetch(port, settings)

    assert time.monotonic() - started < 2


def test_an_internal_address_is_refused_when_connecting():
    # Even if the first check missed it, advocate refuses the connection itself.
    port = _serve(head_delay=0, body_delay=0)
    with (
        patch("oauth2_provider.cimd._resolve_and_validate", return_value=["127.0.0.1"]),
        pytest.raises(CIMDError, match="could not fetch"),
    ):
        MCPMetadataFetcher().fetch(f"https://client.example:{port}/client.json")


def test_an_internal_address_is_refused_even_when_webhooks_may_reach_it(settings):
    settings.JADAWEL_WEBHOOKS_ALLOW_PRIVATE_ADDRESS = True
    with (
        patch(
            "socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("169.254.169.254", 443))],
        ),
        pytest.raises(CIMDError, match="non-public"),
    ):
        MCPMetadataFetcher().fetch(CLIENT_ID)


def test_the_operators_hostname_block_list_applies(settings):
    settings.JADAWEL_WEBHOOKS_URL_REGEX_BLACKLIST = [re.compile(r"client\.example")]
    with pytest.raises(CIMDError, match="blocked"):
        MCPMetadataFetcher().fetch(CLIENT_ID)


@pytest.mark.parametrize(
    "host",
    [
        "api.jadawel.example",
        "API.Jadawel.example.",
        "app.jadawel.example",
        "extra.jadawel.example",
        "files.jadawel.example",
        "shop.sites.example",
        "app.customer.example",
        "xn--mgbaal8b0b9b2b.example",
    ],
)
def test_a_document_on_an_own_host_is_refused(host, data_fixture):
    # A user could serve it, for example with the response of a workflow webhook, and
    # the app would then seem to come from Jadawel.
    data_fixture.create_builder_custom_domain(domain_name="app.customer.example")
    data_fixture.create_builder_custom_domain(
        domain_name="xn--mgbaal8b0b9b2b.example".encode().decode("idna")
    )
    with (
        override_settings(
            PUBLIC_BACKEND_HOSTNAME="api.jadawel.example",
            PUBLIC_WEB_FRONTEND_HOSTNAME="app.jadawel.example",
            EXTRA_PUBLIC_BACKEND_HOSTNAMES=["extra.jadawel.example"],
            MEDIA_URL_HOSTNAME="files.jadawel.example",
            JADAWEL_BUILDER_DOMAINS=["sites.example"],
        ),
        patch.object(MCPMetadataFetcher, "download") as download,
    ):
        with pytest.raises(CIMDError, match="belongs to this server"):
            MCPMetadataFetcher().fetch(f"https://{host}/client.json")
        download.assert_not_called()

        download.return_value = ({}, 300)
        MCPMetadataFetcher().fetch("https://claude.ai/client.json")
        download.assert_called_once()
