"""Local ChatGPT plan connection and provider integration surface."""

from openminion.base.config import OpenMinionConfig
from openminion.base.config.env import EnvironmentConfig
from openminion.base.config.env.schema import EnvValidationResult

from .providers.openai.chatgpt.auth import ChatGPTAccounts
from .providers.openai.chatgpt.config import provider_settings
from .providers.openai.chatgpt.constants import API_URL, USAGE_URL
from .providers.openai.chatgpt.provider import OpenAIAuthProvider
from .providers.openai.chatgpt.storage import write_private_json

__all__ = [
    "API_URL",
    "USAGE_URL",
    "ChatGPTAccounts",
    "OpenAIAuthProvider",
    "provider_settings",
    "write_private_json",
    "validate_credentials",
    "EnvValidationResult",
]


def validate_credentials(
    *,
    provider_name: str,
    env: EnvironmentConfig,
    config: OpenMinionConfig | None = None,
) -> EnvValidationResult:
    """Recognize a saved subscription grant during the normal startup checks."""
    import time
    from dataclasses import asdict
    from openminion.base.config.env.schema import (
        EnvValidationResult,
        validate_for_provider,
    )
    from openminion.modules.llm.errors import LLMCtlError
    from .providers.openai.chatgpt.constants import REQUIRED_SCOPES

    settings = config.module_configs.get("chatgpt", {}) if config else {}
    if (
        config is None
        or provider_name != "openai"
        or settings.get("enabled") is not True
    ):
        return validate_for_provider(
            provider_name=provider_name, env=env, config=config
        )
    try:
        payload = provider_settings(settings, asdict(config.providers.openai))
        saved = ChatGPTAccounts.from_config(payload).selected(
            settings.get("account", "")
        )
        if not saved.get("access_token") or not REQUIRED_SCOPES.issubset(
            saved.get("scopes", [])
        ):
            raise LLMCtlError(
                "AUTH_ERROR", "Reconnect ChatGPT with openminion-chatgpt login."
            )
        if saved.get("expires_at", 0) <= time.time() and not saved.get("refresh_token"):
            raise LLMCtlError(
                "AUTH_ERROR", "ChatGPT session expired; run openminion-chatgpt login."
            )
        return EnvValidationResult(ok=True)
    except LLMCtlError as exc:
        return EnvValidationResult(ok=False, errors=(exc.message,))
