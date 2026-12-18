"""Select API-key or ChatGPT-plan transport without changing existing adapters."""

from collections.abc import Iterator
from typing import Any

from openminion.modules.llm.schemas import LLMRequest, LLMResponse, LLMStreamEvent
from ...transport.client import ProviderHTTPClient
from ..adapter import OpenAIProvider
from . import adapter
from .auth import ChatGPTAccounts


class OpenAIAuthProvider(OpenAIProvider):
    def __init__(self) -> None:
        super().__init__()
        self._chatgpt_client = ProviderHTTPClient(follow_redirects=False)

    def close(self) -> None:
        self._chatgpt_client.close()
        super().close()

    def complete(self, request: LLMRequest, config: dict[str, Any]) -> LLMResponse:
        if config.get("auth_mode") == "chatgpt":
            return adapter.complete(request, config, self._chatgpt_client)
        return super().complete(request, config)

    def stream(
        self, request: LLMRequest, config: dict[str, Any]
    ) -> Iterator[LLMStreamEvent]:
        if config.get("auth_mode") == "chatgpt":
            yield from adapter.stream(request, config, self._chatgpt_client)
        else:
            yield from super().stream(request, config)

    def list_models(self, config: dict[str, Any]) -> list[str]:
        if config.get("auth_mode") == "chatgpt":
            accounts = ChatGPTAccounts.from_config(config)
            return [
                item["slug"]
                for item in accounts.models(config.get("chatgpt_account", ""))
            ]
        return super().list_models(config)

    def healthcheck(self, config: dict[str, Any]) -> dict[str, Any]:
        if config.get("auth_mode") == "chatgpt":
            account = ChatGPTAccounts.from_config(config).selected(
                config.get("chatgpt_account", "")
            )
            return {
                "ok": bool(account.get("access_token")),
                "provider": self.name,
                "auth_mode": "chatgpt",
            }
        return super().healthcheck(config)


def openai_provider() -> OpenAIAuthProvider:
    return OpenAIAuthProvider()
