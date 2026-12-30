"""
A workspace member chooses the server of an SMTP or AI integration, so it must not
reach the internal network, nor receive the credentials of the instance.
"""

import smtplib
import socket
from unittest.mock import patch

from django.core.mail import get_connection

import pytest

from jadawel.api.exceptions import RequestBodyValidationException
from jadawel.contrib.integrations.ai.integration_types import AIIntegrationType
from jadawel.contrib.integrations.ai.models import AIIntegration
from jadawel.contrib.integrations.core.smtp import IntegrationEmailBackend
from jadawel.contrib.integrations.utils import is_url_address_allowed
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
)
from jadawel.test_utils.pytest_conftest import FakeDispatchContext


def resolve_to(ip):
    def getaddrinfo(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]

    return patch("socket.getaddrinfo", getaddrinfo)


@pytest.fixture
def smtp_service(data_fixture):
    return data_fixture.create_core_smtp_email_service(
        integration=data_fixture.create_smtp_integration(
            host="mail.example.com", port=2525, use_tls=False
        ),
        from_email="'sender@example.com'",
        to_emails="'recipient@example.com'",
        subject="'Subject'",
        body="'Body'",
    )


@pytest.mark.django_db
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "169.254.169.254"])
def test_smtp_step_cannot_reach_a_private_address(smtp_service, ip):
    with (
        resolve_to(ip),
        patch("socket.socket.connect") as connect,
        pytest.raises(ServiceImproperlyConfiguredDispatchException) as exc_info,
    ):
        smtp_service.get_type().dispatch(smtp_service, FakeDispatchContext())
    assert "can't point to a private address" in str(exc_info.value)
    connect.assert_not_called()


@pytest.mark.parametrize("allow_private,ip", [(False, "1.1.1.1"), (True, "10.0.0.5")])
def test_smtp_connects_to_an_allowed_address(settings, allow_private, ip):
    settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS = allow_private
    connection = IntegrationEmailBackend(host="mail.example.com", port=2525)
    with (
        resolve_to(ip),
        patch("socket.socket.connect", side_effect=ConnectionRefusedError) as connect,
        pytest.raises(ConnectionRefusedError),
    ):
        connection.open()
    connect.assert_called_once_with((ip, 2525))


def test_smtp_never_uses_the_credentials_of_the_instance(settings):
    settings.EMAIL_HOST_USER = "instance"
    settings.EMAIL_HOST_PASSWORD = "instance-password"
    settings.EMAIL_USE_SSL = True
    connection = get_connection(
        backend="jadawel.contrib.integrations.core.smtp.IntegrationEmailBackend",
        host="mail.example.com",
        port=587,
        username=None,
        password=None,
        use_tls=True,
    )
    assert (connection.username, connection.password) == ("", "")
    assert issubclass(connection.connection_class, smtplib.SMTP)


@pytest.mark.django_db
def test_smtp_without_a_host_does_not_use_the_server_of_the_instance(smtp_service):
    integration = smtp_service.integration.specific
    integration.host = ""
    integration.save()
    smtp_service.integration = integration
    with pytest.raises(ServiceImproperlyConfiguredDispatchException) as exc_info:
        smtp_service.get_type().dispatch(smtp_service, FakeDispatchContext())
    assert "host of the SMTP integration is missing" in str(exc_info.value)


def test_is_url_address_allowed(settings):
    for url in ["http://ollama:11434", "ollama:11434", "https://ai.example.com/v1"]:
        with resolve_to("10.0.0.5"):
            assert is_url_address_allowed(url) is False
        with resolve_to("1.1.1.1"):
            assert is_url_address_allowed(url) is True

    settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS = True
    with resolve_to("10.0.0.5"):
        assert is_url_address_allowed("http://ollama:11434") is True


@pytest.mark.django_db
@pytest.mark.parametrize(
    "ai_settings",
    [
        {"openai": {"base_url": "https://ai.example.com/v1"}},
        {"ollama": {"host": "http://ollama:11434"}},
    ],
)
def test_ai_integration_cannot_use_a_private_address(data_fixture, ai_settings):
    user = data_fixture.create_user()
    application = data_fixture.create_automation_application(user=user)
    integration_type = AIIntegrationType()
    [provider_type] = ai_settings

    with resolve_to("10.0.0.5"), pytest.raises(RequestBodyValidationException):
        integration_type.prepare_values({"ai_settings": ai_settings}, user)
    with resolve_to("1.1.1.1"):
        integration_type.prepare_values({"ai_settings": ai_settings}, user)

    # The address can change after saving, and the workspace settings are used too.
    integration = data_fixture.create_integration(
        AIIntegration, application=application, ai_settings=ai_settings
    )
    inheriting = data_fixture.create_integration(
        AIIntegration, application=application, ai_settings={}
    )
    application.workspace.generative_ai_models_settings = ai_settings
    application.workspace.save()
    for used in [integration, inheriting]:
        with (
            resolve_to("10.0.0.5"),
            pytest.raises(ServiceImproperlyConfiguredDispatchException),
        ):
            integration_type.get_dispatch_settings(used, provider_type)
        with resolve_to("1.1.1.1"):
            integration_type.get_dispatch_settings(used, provider_type)
