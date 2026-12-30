import socket
from typing import Callable
from urllib.parse import urlsplit

from django.conf import settings

import requests

import advocate
from advocate.addrvalidator import AddrValidator


def get_http_request_function() -> Callable:
    """
    Return the appropriate request function based on production environment
    or settings.
    In production mode, the advocate library is used so that the internal
    network can't be reached. This can be disabled by changing the Django
    setting INTEGRATIONS_ALLOW_PRIVATE_ADDRESS.
    """

    if settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS is True:
        return requests.request
    else:
        return advocate.request


def get_address_validator() -> AddrValidator:
    """
    Returns the validator advocate uses for HTTP requests, but for any port. Given
    neither list, advocate only allows the common HTTP ports.
    """

    return AddrValidator(port_blacklist={0})


def is_url_address_allowed(url: str) -> bool:
    """
    Whether the server of a URL a workspace member chose may be reached. It may not if
    its hostname resolves to an address of the internal network, unless
    INTEGRATIONS_ALLOW_PRIVATE_ADDRESS is set.

    :param url: The URL, or a host with an optional port.
    :return: Whether the address is allowed. A hostname that doesn't resolve is, as
        no connection can be made to it.
    """

    if settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS is True:
        return True

    try:
        hostname = urlsplit(url if "://" in url else f"//{url}").hostname
        records = socket.getaddrinfo(hostname, None, 0, socket.SOCK_STREAM)
    except ValueError:
        return False
    except socket.gaierror:
        return True

    validator = get_address_validator()
    return all(validator.is_ip_allowed(record[4][0]) for record in records)
