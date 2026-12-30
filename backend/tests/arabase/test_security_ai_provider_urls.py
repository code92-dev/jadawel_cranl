"""
A workspace member chooses the server of an AI provider in the settings of the
workspace or of an AI integration. It must not reach the internal network, also not
through a redirect or a changing DNS answer, nor receive the key of the instance.
"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from django.test import override_settings

import pytest

from advocate.addrvalidator import AddrValidator
from arabase.sanad.agent import build_ai_model
from jadawel.contrib.integrations.ai.integration_types import AIIntegrationType
from jadawel.contrib.integrations.ai.models import AIIntegration
from jadawel.core.generative_ai.exceptions import GenerativeAIPromptError
from jadawel.core.generative_ai.registries import generative_ai_model_type_registry
from jadawel.core.services.exceptions import (
    ServiceImproperlyConfiguredDispatchException,
)

INSTANCE_KEY = "sk-instance"
WORKSPACE_KEY = "sk-workspace"
PUBLIC = "ai.example.com"
INTERNAL = "internal.example.com"

INSTANCE = {
    "JADAWEL_OPENAI_API_KEY": INSTANCE_KEY,
    "JADAWEL_OPENAI_ORGANIZATION": "org-instance",
    "JADAWEL_OPENAI_BASE_URL": None,
    "JADAWEL_OPENAI_MODELS": ["m"],
    "JADAWEL_OLLAMA_HOST": None,
    "JADAWEL_OLLAMA_MODELS": ["m"],
}


class _Handler(BaseHTTPRequestHandler):
    """Answers like an OpenAI compatible API, or redirects to another server."""

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.received.append(dict(self.headers))
        if self.server.redirect_to:
            status, url = self.server.redirect_to
            self.send_response(status)
            self.send_header("Location", url + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.endswith("/chat/completions"):
            message = {"role": "assistant", "content": "pong"}
            body = {
                "id": "1",
                "object": "chat.completion",
                "created": 1,
                "model": "m",
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            }
        elif self.path.endswith("/files"):
            body = {"id": "file-1", "object": "file"}
        else:
            text = {"type": "output_text", "text": "pong", "annotations": []}
            body = {
                "id": "resp_1",
                "object": "response",
                "created_at": 1,
                "model": "m",
                "status": "completed",
                "output": [
                    {
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "status": "completed",
                        "content": [text],
                    }
                ],
                "parallel_tool_calls": True,
                "tool_choice": "auto",
                "tools": [],
            }
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # A 302 turns the request into a GET.
    do_GET = do_POST

    def log_message(self, *args):
        pass


def _serve(address):
    server = ThreadingHTTPServer((address, 0), _Handler)
    server.received = []
    server.redirect_to = None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def servers():
    """
    A server that counts as public, at 127.0.0.1, and one of the internal network, at
    127.0.0.2.
    """

    public, internal = _serve("127.0.0.1"), _serve("127.0.0.2")
    is_ip_allowed = AddrValidator.is_ip_allowed
    with (
        patch.object(
            AddrValidator,
            "is_ip_allowed",
            lambda self, ip, *args, **kwargs: (
                str(ip) == "127.0.0.1" or is_ip_allowed(self, ip, *args, **kwargs)
            ),
        ),
        override_settings(**INSTANCE),
    ):
        yield public, internal
    for server in (public, internal):
        server.shutdown()
        server.server_close()


@pytest.fixture
def resolver():
    """Resolves the two hostnames, taking the next answer of each every time."""

    answers = {PUBLIC: ["127.0.0.1"], INTERNAL: ["127.0.0.2"]}
    real = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in answers:
            return real(host, port, *args, **kwargs)
        queue = answers[name]
        ip = queue.pop(0) if len(queue) > 1 else queue[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]

    with patch("socket.getaddrinfo", getaddrinfo):
        yield answers


def _url(host, server):
    return f"http://{host}:{server.server_address[1]}"


def _settings(provider, url, **extra):
    if provider == "openai":
        return {"openai": {"base_url": f"{url}/v1", **extra}}
    return {"ollama": {"host": url, **extra}}


@pytest.fixture
def ask(data_fixture):
    """
    Prompts a provider with the settings the way an AI field, which reads those of the
    workspace, or an AI integration does.
    """

    user = data_fixture.create_user()
    workspace = data_fixture.create_workspace(user=user)

    def _ask(used_by, settings):
        [provider] = settings
        override = None
        if used_by == "integration":
            integration = data_fixture.create_integration(
                AIIntegration,
                application=data_fixture.create_automation_application(
                    user=user, workspace=workspace
                ),
                ai_settings=settings,
            )
            override = AIIntegrationType().get_dispatch_settings(integration, provider)
        else:
            workspace.generative_ai_models_settings = settings
            workspace.save()
        return generative_ai_model_type_registry.get(provider).prompt(
            "m", "ping", workspace, settings_override=override
        )

    _ask.workspace = workspace
    return _ask


USED_BY = pytest.mark.parametrize("used_by", ["workspace", "integration"])
PROVIDERS = pytest.mark.parametrize("provider", ["openai", "ollama"])
REFUSED = (GenerativeAIPromptError, ServiceImproperlyConfiguredDispatchException)


@pytest.mark.django_db
@USED_BY
@PROVIDERS
def test_member_provider_at_a_public_address_works(
    servers, resolver, ask, provider, used_by
):
    public, _ = servers
    settings = _settings(provider, _url(PUBLIC, public), api_key=WORKSPACE_KEY)
    assert ask(used_by, settings) == "pong"
    assert len(public.received) == 1


@pytest.mark.django_db
@USED_BY
@PROVIDERS
def test_member_provider_cannot_reach_a_private_address(
    servers, resolver, ask, provider, used_by
):
    _, internal = servers
    with pytest.raises(REFUSED) as error:
        ask(
            used_by,
            _settings(provider, _url(INTERNAL, internal), api_key=WORKSPACE_KEY),
        )
    assert internal.received == []
    assert "private" in str(error.value)
    # It would tell what an internal name resolves to.
    assert "127.0.0.2" not in str(error.value)


@pytest.mark.django_db
@USED_BY
@PROVIDERS
@pytest.mark.parametrize("status", [302, 307])
def test_member_provider_is_not_redirected(
    servers, resolver, ask, provider, used_by, status
):
    public, internal = servers
    public.redirect_to = (status, _url(INTERNAL, internal))
    with pytest.raises(GenerativeAIPromptError):
        ask(used_by, _settings(provider, _url(PUBLIC, public), api_key=WORKSPACE_KEY))
    assert public.received
    assert internal.received == []


@pytest.mark.django_db
@USED_BY
@PROVIDERS
def test_member_provider_cannot_resolve_to_another_address_when_connecting(
    servers, resolver, ask, provider, used_by
):
    _, internal = servers
    # Public when it's checked beforehand, internal afterwards.
    resolver[PUBLIC][:] = ["1.1.1.1"] * (used_by == "integration") + ["127.0.0.2"]
    with pytest.raises(GenerativeAIPromptError):
        ask(used_by, _settings(provider, _url(PUBLIC, internal), api_key=WORKSPACE_KEY))
    assert internal.received == []


@pytest.mark.django_db
def test_file_uploads_and_sanad_cannot_reach_a_private_address(servers, resolver, ask):
    import asyncio

    from openai import APIConnectionError
    from pydantic_ai import Agent

    public, internal = servers
    model_type = generative_ai_model_type_registry.get("openai")
    for server, host in ((public, PUBLIC), (internal, INTERNAL)):
        ask.workspace.generative_ai_models_settings = _settings(
            "openai", _url(host, server), api_key=WORKSPACE_KEY
        )
        client = model_type.file_handler._get_upload_client(ask.workspace)
        model = build_ai_model("openai/m", ask.workspace)
        if server is public:
            client.files.create(file=("a.txt", b"a"), purpose="user_data")
            assert asyncio.run(Agent(model).run("ping")).output == "pong"
        else:
            with pytest.raises(APIConnectionError):
                client.files.create(file=("a.txt", b"a"), purpose="user_data")
            with pytest.raises(Exception):
                asyncio.run(Agent(model).run("ping"))
    assert len(public.received) == 2
    assert internal.received == []


@pytest.mark.django_db
def test_member_url_never_gets_the_key_of_the_instance(servers, resolver, ask):
    public, _ = servers
    model_type = generative_ai_model_type_registry.get("openai")
    settings = _settings("openai", _url(PUBLIC, public))

    # The provider can't be used without a key of the workspace.
    ask.workspace.generative_ai_models_settings = settings
    assert model_type.get_api_key(ask.workspace) is None
    assert not model_type.is_enabled(ask.workspace)
    ask("workspace", settings)
    model_type.file_handler._get_upload_client(ask.workspace).files.create(
        file=("a.txt", b"a"), purpose="user_data"
    )
    ask("integration", settings)
    assert len(public.received) == 3
    assert INSTANCE_KEY not in str(public.received)
    assert "org-instance" not in str(public.received)

    settings["openai"]["api_key"] = WORKSPACE_KEY
    ask("workspace", settings)
    assert WORKSPACE_KEY in str(public.received[-1])

    # The key of the workspace isn't sent to the server of an integration either, but
    # the server of the workspace may get a key of an integration.
    override = _settings("openai", "https://other.example.com")["openai"]
    assert model_type.get_api_key(ask.workspace, override) is None
    assert model_type.get_api_key(ask.workspace, {"api_key": "own"}) == "own"
    assert model_type.get_api_key(ask.workspace, {"models": ["m"]}) == WORKSPACE_KEY


@pytest.mark.django_db
def test_without_a_member_url_the_key_of_the_instance_is_used(ask):
    model_type = generative_ai_model_type_registry.get("openai")
    with override_settings(**INSTANCE):
        for settings in ({}, {"openai": {"models": ["m"], "base_url": ""}}):
            ask.workspace.generative_ai_models_settings = settings
            assert model_type.get_api_key(ask.workspace) == INSTANCE_KEY
            assert model_type.get_organization(ask.workspace) == "org-instance"
            assert model_type.is_enabled(ask.workspace)


@pytest.mark.django_db
@PROVIDERS
@pytest.mark.parametrize("set_by", ["environment", "admin"])
def test_instance_provider_may_use_any_address(
    servers, resolver, ask, provider, set_by
):
    _, internal = servers
    [values] = _settings(provider, _url(INTERNAL, internal)).values()
    [(name, url)] = values.items()
    model_type = generative_ai_model_type_registry.get(provider)
    if set_by == "environment":
        with override_settings(
            **{
                "openai": {"JADAWEL_OPENAI_BASE_URL": url},
                "ollama": {"JADAWEL_OLLAMA_HOST": url},
            }[provider]
        ):
            assert model_type.prompt("m", "ping", ask.workspace) == "pong"
    else:
        with patch.object(
            generative_ai_model_type_registry,
            "instance_settings_getter",
            lambda type_, key: url if (type_, key) == (provider, name) else None,
        ):
            assert model_type.prompt("m", "ping", ask.workspace) == "pong"
    assert len(internal.received) == 1


@pytest.mark.django_db
@USED_BY
@PROVIDERS
def test_member_provider_may_use_a_private_address_when_allowed(
    servers, resolver, ask, provider, used_by, settings
):
    settings.INTEGRATIONS_ALLOW_PRIVATE_ADDRESS = True
    _, internal = servers
    member = _settings(provider, _url(INTERNAL, internal), api_key=WORKSPACE_KEY)
    assert ask(used_by, member) == "pong"
