import smtplib

from django.conf import settings
from django.core.mail.backends.smtp import EmailBackend

from advocate.connection import validating_create_connection
from jadawel.contrib.integrations.utils import get_address_validator

SMTP_TIMEOUT_SECONDS = 30


class PublicAddressSMTP(smtplib.SMTP):
    """
    An SMTP client that can't reach the internal network. The address is validated
    when connecting, so a hostname can't resolve to something else in between.
    """

    def _get_socket(self, host, port, timeout):
        return validating_create_connection(
            (host, port),
            timeout,
            self.source_address,
            validator=get_address_validator(),
        )


class IntegrationEmailBackend(EmailBackend):
    """
    Sends through the SMTP server of an integration, which a workspace member chose.
    Unlike the parent class, a missing username or password never falls back to the
    ones of the instance, because they would then be sent to that server.
    """

    def __init__(self, username=None, password=None, **kwargs):
        super().__init__(
            username=username or "",
            password=password or "",
            timeout=SMTP_TIMEOUT_SECONDS,
            use_ssl=False,
            **kwargs,
        )

    @property
    def connection_class(self):
        if settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS is True:
            return smtplib.SMTP
        return PublicAddressSMTP
