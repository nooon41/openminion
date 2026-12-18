"""Validate the optional ChatGPT authentication section at the LLM boundary."""

from pathlib import Path
from typing import Any

from openminion.modules.llm.errors import LLMCtlError
from .constants import API_URL


def provider_settings(
    settings: dict[str, Any], provider: dict[str, Any]
) -> dict[str, Any]:
    path = settings.get("auth_file")
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise LLMCtlError(
            "INVALID_ARGUMENT",
            "chatgpt.auth_file must be an absolute path. Run openminion-chatgpt setup.",
        )
    if str(provider.get("base_url") or API_URL).rstrip("/") != API_URL:
        raise LLMCtlError(
            "INVALID_ARGUMENT",
            "ChatGPT plan access requires the official OpenAI API URL.",
        )
    account = settings.get("account", "")
    if not isinstance(account, str):
        raise LLMCtlError(
            "INVALID_ARGUMENT",
            "chatgpt.account must be a connection ID or an empty string.",
        )
    return {
        **provider,
        "auth_mode": "chatgpt",
        "chatgpt_auth_file": path,
        "chatgpt_account": account,
        "api_key": "",
        "api_key_env": "",
    }
