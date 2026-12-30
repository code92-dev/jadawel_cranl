from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING, Any, Callable, Optional

from django.conf import settings

from jadawel.core.models import Workspace

from .http import (
    allows_private_ai_provider_addresses,
    create_public_address_async_client,
    create_public_address_client,
)
from .registries import FileHandler, GenerativeAIModelType

if TYPE_CHECKING:
    from baserow_premium.fields.ai_file import AIFile


_IMAGE_EXTENSIONS = {".gif", ".jpg", ".jpeg", ".png", ".webp"}
_TEXT_EXTENSIONS = {".csv", ".html", ".json", ".md", ".txt", ".tex"}


class EmbedOnlyFileHandler(FileHandler):
    """For providers that only support embedding/inlining (no upload API).
    Images and PDFs are embedded; small text files are inlined."""

    _EMBEDDABLE_EXTENSIONS = _IMAGE_EXTENSIONS | {".pdf"}
    _INLINEABLE_EXTENSIONS = _TEXT_EXTENSIONS


class OpenAIFileHandler(FileHandler):
    """OpenAI file handler with Files API upload support."""

    _EMBEDDABLE_EXTENSIONS = _IMAGE_EXTENSIONS
    _INLINEABLE_EXTENSIONS = _TEXT_EXTENSIONS
    _UPLOADABLE_EXTENSIONS = {
        ".csv",
        ".doc",
        ".docx",
        ".html",
        ".json",
        ".md",
        ".pdf",
        ".pptx",
        ".txt",
        ".tex",
        ".xlsx",
        ".xls",
    }
    # https://developers.openai.com/api/docs/guides/file-inputs
    _MAX_EMBED_PAYLOAD_BYTES = 45 * 1024 * 1024  # 50 MB minus headroom
    _MAX_EMBEDS_PER_REQUEST = 500

    def __init__(self, model_type: OpenAIGenerativeAIModelType):
        self._model_type = model_type

    def _get_max_upload_bytes(self) -> int:
        """
        Return the maximum upload size in bytes, capped at 512 MB.

        :return: Max upload size in bytes.
        """

        return (
            min(512, settings.JADAWEL_OPENAI_UPLOADED_FILE_SIZE_LIMIT_MB) * 1024 * 1024
        )

    def _can_upload_file(self, ext: str, size: int) -> bool:
        return (
            ext in self._UPLOADABLE_EXTENSIONS and size <= self._get_max_upload_bytes()
        )

    def _get_upload_client(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        """
        Return a synchronous OpenAI client for file operations.

        :param workspace: The workspace for settings resolution.
        :param settings_override: Optional provider settings override.
        :return: An ``openai.OpenAI`` client instance.
        """

        from openai import OpenAI

        return OpenAI(
            **self._model_type.get_client_options(
                workspace, settings_override, create_public_address_client
            )
        )

    def _upload(
        self,
        ai_file: "AIFile",
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> None:
        from pydantic_ai import UploadedFile

        data = ai_file.read_content()
        client = self._get_upload_client(workspace, settings_override)
        uploaded = client.files.create(file=(ai_file.name, data), purpose="user_data")
        ai_file.provider_file_id = uploaded.id
        ai_file.content = UploadedFile(
            file_id=uploaded.id,
            provider_name="openai",
            media_type=ai_file.mime_type,
            identifier=ai_file.original_name,
        )

    def delete_file(
        self,
        ai_file: "AIFile",
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> None:
        client = self._get_upload_client(workspace, settings_override)
        client.files.delete(ai_file.provider_file_id)


class AnthropicFileHandler(FileHandler):
    """Anthropic file handler with beta Files API upload for PDFs."""

    # https://platform.claude.com/docs/en/docs/build-with-claude/vision
    # https://platform.claude.com/docs/en/docs/build-with-claude/pdf-support
    # https://docs.anthropic.com/en/docs/build-with-claude/files
    _EMBEDDABLE_EXTENSIONS = _IMAGE_EXTENSIONS
    _INLINEABLE_EXTENSIONS = _TEXT_EXTENSIONS
    _UPLOADABLE_EXTENSIONS = {".pdf"}
    # 5 MB per image, 32 MB per request, 600 images/request, 600 pages
    _MAX_EMBED_PAYLOAD_BYTES = 30 * 1024 * 1024  # 32 MB minus headroom
    _MAX_EMBEDS_PER_REQUEST = 600

    def __init__(self, model_type: AnthropicGenerativeAIModelType):
        self._model_type = model_type

    def _get_sync_client(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        """
        Return a synchronous Anthropic client for file operations.

        :param workspace: The workspace for settings resolution.
        :param settings_override: Optional provider settings override.
        :return: An ``anthropic.Anthropic`` client instance.
        """

        import anthropic

        api_key = self._model_type.get_api_key(workspace, settings_override)
        return anthropic.Anthropic(api_key=api_key)

    def _upload(
        self,
        ai_file: "AIFile",
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> None:
        from pydantic_ai import UploadedFile

        data = ai_file.read_content()
        client = self._get_sync_client(workspace, settings_override)
        uploaded = client.beta.files.upload(file=(ai_file.name, data))
        ai_file.provider_file_id = uploaded.id
        ai_file.content = UploadedFile(
            file_id=uploaded.id,
            provider_name="anthropic",
            media_type=ai_file.mime_type,
            identifier=ai_file.original_name,
        )

    def delete_file(
        self,
        ai_file: "AIFile",
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> None:
        client = self._get_sync_client(workspace, settings_override)
        client.beta.files.delete(ai_file.provider_file_id)


# ---------------------------------------------------------------------------
# Model types
# ---------------------------------------------------------------------------


class BaseOpenAIGenerativeAIModelType(GenerativeAIModelType):
    def get_client_options(
        self,
        workspace: Optional[Workspace],
        settings_override: Optional[dict[str, Any]],
        create_http_client: Callable[[], Any],
    ) -> dict[str, Any]:
        """
        Jadawel fork: returns the arguments for a client of the OpenAI SDK. If a
        workspace member chose the server, the client can't reach the internal network
        and never gets the credentials of the instance.

        :param workspace: The workspace for settings resolution.
        :param settings_override: Optional provider settings override.
        :param create_http_client: Creates the HTTP client to use when a
            workspace member chose the server.
        :return: The arguments.
        """

        options = {
            "api_key": self.get_api_key(workspace, settings_override),
            "organization": self.get_organization(workspace, settings_override),
            "base_url": self.get_base_url(workspace, settings_override),
        }
        if self.get_member_settings_with_url(workspace, settings_override) is not None:
            # Without a key, the SDK takes the one of the environment.
            options["api_key"] = options["api_key"] or "no-key"
            if not allows_private_ai_provider_addresses():
                options["http_client"] = create_http_client()
        return options

    def get_api_key(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.get_credential(
            workspace,
            "api_key",
            settings_override,
            default=settings.JADAWEL_OPENAI_API_KEY,
        )

    def get_enabled_models(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> list[str]:
        workspace_models = self.get_workspace_setting(
            workspace, "models", settings_override
        )
        return workspace_models or settings.JADAWEL_OPENAI_MODELS

    def get_organization(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return self.get_credential(
            workspace,
            "organization",
            settings_override,
            default=settings.JADAWEL_OPENAI_ORGANIZATION,
        )

    def get_base_url(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return None

    def get_ai_model(
        self,
        model_name: str,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        from openai import AsyncOpenAI
        from pydantic_ai.models.openai import OpenAIResponsesModel
        from pydantic_ai.providers.openai import OpenAIProvider

        client = AsyncOpenAI(
            **self.get_client_options(
                workspace, settings_override, create_public_address_async_client
            )
        )
        return OpenAIResponsesModel(
            model_name, provider=OpenAIProvider(openai_client=client)
        )

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import BaseOpenAISettingsSerializer

        return BaseOpenAISettingsSerializer


class OpenAIGenerativeAIModelType(BaseOpenAIGenerativeAIModelType):
    type = "openai"
    url_setting = "base_url"

    @cached_property
    def file_handler(self) -> OpenAIFileHandler:
        return OpenAIFileHandler(self)

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import OpenAISettingsSerializer

        return OpenAISettingsSerializer

    def get_base_url(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "base_url", settings_override)
            or settings.JADAWEL_OPENAI_BASE_URL
        )


class AnthropicGenerativeAIModelType(GenerativeAIModelType):
    type = "anthropic"

    _FILES_API_BETA = "files-api-2025-04-14"

    @cached_property
    def file_handler(self) -> AnthropicFileHandler:
        return AnthropicFileHandler(self)

    def get_api_key(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "api_key", settings_override)
            or settings.JADAWEL_ANTHROPIC_API_KEY
        )

    def get_enabled_models(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> list[str]:
        workspace_models = self.get_workspace_setting(
            workspace, "models", settings_override
        )
        return workspace_models or settings.JADAWEL_ANTHROPIC_MODELS

    def get_ai_model(
        self,
        model_name: str,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider

        api_key = self.get_api_key(workspace, settings_override)
        return AnthropicModel(model_name, provider=AnthropicProvider(api_key=api_key))

    def _prepare_model_settings(
        self, temperature: Optional[float] = None
    ) -> dict[str, Any]:
        model_settings: dict[str, Any] = {
            "extra_headers": {"anthropic-beta": self._FILES_API_BETA},
        }
        if temperature is not None:
            model_settings["temperature"] = min(temperature, 1)
        return model_settings

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import AnthropicSettingsSerializer

        return AnthropicSettingsSerializer


class MistralGenerativeAIModelType(GenerativeAIModelType):
    # https://docs.mistral.ai/capabilities/vision/
    type = "mistral"

    @cached_property
    def file_handler(self) -> EmbedOnlyFileHandler:
        return EmbedOnlyFileHandler()

    def get_api_key(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "api_key", settings_override)
            or settings.JADAWEL_MISTRAL_API_KEY
        )

    def get_enabled_models(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> list[str]:
        workspace_models = self.get_workspace_setting(
            workspace, "models", settings_override
        )
        return workspace_models or settings.JADAWEL_MISTRAL_MODELS

    def get_ai_model(
        self,
        model_name: str,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        from pydantic_ai.models.mistral import MistralModel
        from pydantic_ai.providers.mistral import MistralProvider

        api_key = self.get_api_key(workspace, settings_override)
        return MistralModel(model_name, provider=MistralProvider(api_key=api_key))

    def _prepare_model_settings(
        self, temperature: Optional[float] = None
    ) -> dict[str, Any]:
        model_settings: dict[str, Any] = {}
        if temperature is not None:
            model_settings["temperature"] = min(temperature, 1)
        return model_settings

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import MistralSettingsSerializer

        return MistralSettingsSerializer


class OllamaGenerativeAIModelType(BaseOpenAIGenerativeAIModelType):
    type = "ollama"
    url_setting = "host"

    @cached_property
    def file_handler(self) -> EmbedOnlyFileHandler:
        return EmbedOnlyFileHandler()

    def get_host(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "host", settings_override)
            or settings.JADAWEL_OLLAMA_HOST
        )

    def get_api_key(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> str:
        return "ollama"

    def get_organization(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> None:
        return None

    def get_base_url(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> str:
        host = self.get_host(workspace, settings_override)
        return f"{host}/v1"

    def get_enabled_models(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> list[str]:
        workspace_models = self.get_workspace_setting(
            workspace, "models", settings_override
        )
        return workspace_models or settings.JADAWEL_OLLAMA_MODELS

    def is_enabled(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> bool:
        host = self.get_host(workspace, settings_override)
        return bool(host) and bool(
            self.get_enabled_models(workspace, settings_override)
        )

    def get_ai_model(
        self,
        model_name: str,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        from openai import AsyncOpenAI
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.ollama import OllamaProvider

        if self.get_member_settings_with_url(workspace, settings_override) is not None:
            client = AsyncOpenAI(
                **self.get_client_options(
                    workspace, settings_override, create_public_address_async_client
                )
            )
            provider = OllamaProvider(openai_client=client)
        else:
            host = self.get_host(workspace, settings_override)
            provider = OllamaProvider(base_url=f"{host}/v1")
        return OpenAIChatModel(model_name, provider=provider)

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import OllamaSettingsSerializer

        return OllamaSettingsSerializer


class OpenRouterGenerativeAIModelType(BaseOpenAIGenerativeAIModelType):
    """
    The OpenRouter API is compatible with the OpenAI API.
    """

    type = "openrouter"

    @cached_property
    def file_handler(self) -> EmbedOnlyFileHandler:
        return EmbedOnlyFileHandler()

    def get_api_key(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "api_key", settings_override)
            or settings.JADAWEL_OPENROUTER_API_KEY
        )

    def get_enabled_models(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> list[str]:
        workspace_models = self.get_workspace_setting(
            workspace, "models", settings_override
        )
        return workspace_models or settings.JADAWEL_OPENROUTER_MODELS

    def get_organization(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Optional[str]:
        return (
            self.get_workspace_setting(workspace, "organization", settings_override)
            or settings.JADAWEL_OPENROUTER_ORGANIZATION
        )

    def get_base_url(
        self,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> str:
        return "https://openrouter.ai/api/v1"

    def get_ai_model(
        self,
        model_name: str,
        workspace: Optional[Workspace] = None,
        settings_override: Optional[dict[str, Any]] = None,
    ) -> Any:
        from openai import AsyncOpenAI
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openrouter import OpenRouterProvider

        api_key = self.get_api_key(workspace, settings_override)
        organization = self.get_organization(workspace, settings_override)
        client = AsyncOpenAI(
            api_key=api_key,
            organization=organization,
            base_url="https://openrouter.ai/api/v1",
        )
        return OpenAIChatModel(
            model_name, provider=OpenRouterProvider(openai_client=client)
        )

    def get_settings_serializer(self) -> type:
        from jadawel.api.generative_ai.serializers import OpenRouterSettingsSerializer

        return OpenRouterSettingsSerializer
