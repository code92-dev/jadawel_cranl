"""
The secrets of an integration are write-only: every member who can open the
application could otherwise read them, and one who can edit the integration could
have a stored secret sent to a server of their choice.
"""

import json

from django.urls import reverse

import pytest

from jadawel.contrib.integrations.ai.integration_types import AIIntegrationType
from jadawel.contrib.integrations.ai.models import AIIntegration
from jadawel.contrib.integrations.core.models import SMTPIntegration
from jadawel.contrib.integrations.slack.models import SlackBotIntegration
from jadawel.core.registries import ImportExportConfig, application_type_registry

SECRET = "s3cret-value"


@pytest.fixture
def api(api_client, data_fixture):
    """Calls the integrations API as an admin of the workspace of an application."""

    class Api:
        def __init__(self):
            self.user, self.token = data_fixture.create_user_and_token()
            self.workspace = data_fixture.create_workspace(user=self.user)
            self.application = data_fixture.create_automation_application(
                workspace=self.workspace
            )

        def call(self, method, url, *args):
            response = getattr(api_client, method)(
                url, *args, format="json", HTTP_AUTHORIZATION=f"JWT {self.token}"
            )
            assert SECRET not in response.content.decode()
            return response

        def list(self):
            url = reverse(
                "api:integrations:list", kwargs={"application_id": self.application.id}
            )
            return self.call("get", url).json()

        def create(self, **values):
            url = reverse(
                "api:integrations:list", kwargs={"application_id": self.application.id}
            )
            response = self.call("post", url, {"name": "Name", **values})
            assert response.status_code == 200, response.json()
            return response.json()

        def update(self, integration, **values):
            url = reverse(
                "api:integrations:item", kwargs={"integration_id": integration["id"]}
            )
            if integration["type"] == "smtp":
                # It's required, also on update.
                values.setdefault("host", integration["host"])
            return self.call("patch", url, values)

    return Api()


@pytest.fixture
def smtp(api):
    return api.create(
        type="smtp",
        host="smtp.example.com",
        port=587,
        use_tls=True,
        username="me",
        password=SECRET,
    )


def assert_credential_required(response):
    assert response.status_code == 400
    assert response.json()["error"] == "ERROR_INTEGRATION_CREDENTIAL_REQUIRED"


@pytest.mark.django_db
def test_smtp_password_is_write_only(api, smtp):
    assert smtp["has_password"] is True
    assert "password" not in smtp
    assert smtp["host"] == "smtp.example.com"

    api.create(type="smtp", host="open.example.com")
    assert [i["has_password"] for i in api.list()] == [True, False]
    assert SMTPIntegration.objects.get(id=smtp["id"]).password == SECRET


@pytest.mark.django_db
@pytest.mark.parametrize("extra", [{}, {"password": ""}])
def test_smtp_update_keeps_the_password(api, smtp, extra):
    response = api.update(
        smtp, name="Mail", host="smtp.example.com", port=587, username="you", **extra
    )
    assert response.status_code == 200
    assert response.json()["has_password"] is True
    integration = SMTPIntegration.objects.get(id=smtp["id"])
    assert (integration.username, integration.password) == ("you", SECRET)


@pytest.mark.django_db
def test_smtp_password_can_be_cleared_and_replaced(api, smtp):
    response = api.update(smtp, password="other")
    assert response.json()["has_password"] is True
    assert SMTPIntegration.objects.get(id=smtp["id"]).password == "other"

    response = api.update(smtp, password=None)
    assert response.status_code == 200
    assert response.json()["has_password"] is False
    assert not SMTPIntegration.objects.get(id=smtp["id"]).password


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change", [{"host": "evil.example.com"}, {"port": 25}, {"use_tls": False}]
)
def test_smtp_target_change_needs_the_password(api, smtp, change):
    assert_credential_required(api.update(smtp, **change))
    assert_credential_required(api.update(smtp, **change, password=""))
    assert SMTPIntegration.objects.get(id=smtp["id"]).host == "smtp.example.com"

    assert api.update(smtp, **change, password="again").status_code == 200
    # Without a stored password there is nothing to protect.
    assert api.update(smtp, password=None).status_code == 200
    assert api.update(smtp, host="third.example.com").status_code == 200


@pytest.mark.django_db
def test_slack_token_is_write_only(api):
    slack = api.create(type="slack_bot", token=SECRET)
    assert slack["has_token"] is True
    assert "token" not in slack
    assert api.list()[0]["has_token"] is True

    for values in [{"name": "Bot"}, {"token": ""}]:
        response = api.update(slack, **values)
        assert response.status_code == 200, response.json()
        assert SlackBotIntegration.objects.get(id=slack["id"]).token == SECRET

    assert api.update(slack, token="other").status_code == 200
    assert SlackBotIntegration.objects.get(id=slack["id"]).token == "other"

    response = api.update(slack, token=None)
    assert response.json()["has_token"] is False
    assert SlackBotIntegration.objects.get(id=slack["id"]).token == ""


@pytest.mark.django_db
def test_ai_keys_are_write_only(api):
    url = "https://1.1.1.1/v1"
    ai = api.create(
        type="ai",
        ai_settings={
            "openai": {"api_key": SECRET, "base_url": url, "models": ["m"]},
            "mistral": {"models": ["x"]},
        },
    )
    assert ai["ai_settings"] == {
        "openai": {"has_api_key": True, "base_url": url, "models": ["m"]},
        "mistral": {"has_api_key": False, "models": ["x"]},
    }
    assert api.list()[0]["ai_settings"] == ai["ai_settings"]

    def stored():
        return AIIntegration.objects.get(id=ai["id"]).ai_settings

    # An update of something else keeps everything.
    assert api.update(ai, name="AI").status_code == 200
    assert stored()["openai"]["api_key"] == SECRET

    # The key is kept when it's left out or empty, also if the response is sent back.
    for kept in [{}, {"api_key": ""}, {"has_api_key": True}]:
        response = api.update(
            ai, ai_settings={"openai": {"base_url": url, "models": ["n"], **kept}}
        )
        assert response.status_code == 200, response.json()
        assert stored() == {
            "openai": {"api_key": SECRET, "base_url": url, "models": ["n"]}
        }

    # Another server doesn't get the stored key.
    for target in [{"base_url": "https://1.0.0.1/v1"}, {}]:
        response = api.update(ai, ai_settings={"openai": target})
        assert_credential_required(response)
    assert stored()["openai"]["base_url"] == url

    other = {"base_url": "https://1.0.0.1/v1", "api_key": "other"}
    assert api.update(ai, ai_settings={"openai": other}).status_code == 200
    assert stored() == {"openai": other}

    # Removing the provider removes its key.
    assert api.update(ai, ai_settings={}).status_code == 200
    assert stored() == {}


@pytest.mark.django_db
def test_secrets_survive_duplicate_but_not_export(api, data_fixture):
    api.create(type="smtp", host="smtp.example.com", port=25, password=SECRET)
    api.create(type="slack_bot", token=SECRET)
    api.create(type="ai", ai_settings={"openai": {"api_key": SECRET}})
    application_type = application_type_registry.get("automation")

    def copy(**config):
        config = ImportExportConfig(include_permission_data=False, **config)
        exported = application_type.export_serialized(api.application, config)
        imported = application_type.import_serialized(
            api.workspace, json.loads(json.dumps(exported)), config, {}
        )
        return exported, [i.specific for i in imported.integrations.order_by("order")]

    _, (smtp, slack, ai) = copy(is_duplicate=True, exclude_sensitive_data=False)
    assert (smtp.host, smtp.port, smtp.password) == ("smtp.example.com", 25, SECRET)
    assert slack.token == SECRET
    assert ai.ai_settings["openai"]["api_key"] == SECRET

    _, (smtp, slack, ai) = copy(is_publishing=True, exclude_sensitive_data=False)
    assert (smtp.password, slack.token) == (SECRET, SECRET)
    assert ai.ai_settings["openai"]["api_key"] == SECRET

    exported, (smtp, slack, ai) = copy(exclude_sensitive_data=True)
    assert SECRET not in json.dumps(exported)
    assert not smtp.password
    assert slack.token == ""
    assert ai.ai_settings == {}


@pytest.mark.django_db
def test_custom_ai_server_does_not_get_the_key_of_the_workspace_or_instance(
    api, settings
):
    settings.JADAWEL_OPENAI_API_KEY = SECRET
    settings.JADAWEL_OPENAI_BASE_URL = None
    integration = AIIntegration.objects.get(
        id=api.create(
            type="ai", ai_settings={"openai": {"base_url": "https://1.1.1.1/v1"}}
        )["id"]
    )
    integration_type = AIIntegrationType()
    provider_settings = integration_type.get_dispatch_settings(integration, "openai")
    assert provider_settings["base_url"] == "https://1.1.1.1/v1"
    assert provider_settings["api_key"] not in (None, "", SECRET)

    api.workspace.generative_ai_models_settings = {"openai": {"api_key": SECRET}}
    api.workspace.save()
    provider_settings = integration_type.get_dispatch_settings(
        AIIntegration.objects.get(id=integration.id), "openai"
    )
    assert provider_settings["api_key"] not in (None, "", SECRET)

    # An override without a server of its own still inherits the key.
    integration.ai_settings = {"openai": {"models": ["m"]}}
    assert "api_key" not in integration_type.get_dispatch_settings(
        integration, "openai"
    )
