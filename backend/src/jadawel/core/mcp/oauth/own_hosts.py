from urllib.parse import urlparse

from django.apps import apps
from django.conf import settings


def _ascii(host: str) -> str:
    """The host the way it is looked up, so every spelling of it compares equal."""

    host = host.strip().rstrip(".").lower()
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def _unicode(host: str) -> str:
    try:
        return host.encode("ascii").decode("idna")
    except UnicodeError:
        return host


def _configured_hosts() -> set[str]:
    hosts = {
        settings.PUBLIC_BACKEND_HOSTNAME,
        settings.PUBLIC_WEB_FRONTEND_HOSTNAME,
        settings.JADAWEL_EMBEDDED_SHARE_HOSTNAME,
        settings.MEDIA_URL_HOSTNAME,
        *settings.EXTRA_PUBLIC_BACKEND_HOSTNAMES,
        *settings.EXTRA_PUBLIC_WEB_FRONTEND_HOSTNAMES,
        # Uploaded files can be served straight from the object storage.
        getattr(settings, "AWS_S3_CUSTOM_DOMAIN", None),
        urlparse(getattr(settings, "AWS_S3_ENDPOINT_URL", None) or "").hostname,
    }
    return {_ascii(host) for host in hosts if host}


def is_own_host(hostname: str) -> bool:
    """
    Whether this Jadawel answers on the host itself. Its users decide what is served
    there: a workflow's webhook, an uploaded file or a published application could
    describe an app that then seems to come from Jadawel.
    """

    host = _ascii(hostname)
    if host in _configured_hosts():
        return True
    for domain in settings.JADAWEL_BUILDER_DOMAINS:
        domain = _ascii(domain.split(":")[0])
        if domain and (host == domain or host.endswith(f".{domain}")):
            return True
    if not apps.is_installed("jadawel.contrib.builder"):
        return False
    names = {host, _unicode(host)}
    return (
        apps.get_model("builder", "Domain").objects.filter(domain_name__in=names)
    ).exists()
