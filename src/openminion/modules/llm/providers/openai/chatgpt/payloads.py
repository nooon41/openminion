"""Translate OpenMinion history and tools into stateless Responses requests."""

from __future__ import annotations

import json
from typing import Any, cast
from collections.abc import Sequence

from ...base import ProviderToolSpec

from openminion.modules.llm.errors import LLMCtlError
from openminion.modules.llm.schemas import LLMRequest, ToolSpec
from ...message_payloads import _messages_openai_like
from ...tool_calling.capabilities import build_tool_schema_name_map
from .constants import TOOL_NAMESPACE


def response_content(content: Any, role: str) -> Any:
    if isinstance(content, str):
        return content
    parts = []
    for part in content:
        if part.get("type") == "text":
            parts.append(
                {
                    "type": "output_text" if role == "assistant" else "input_text",
                    "text": part["text"],
                }
            )
        elif part.get("type") == "image_url":
            image = part["image_url"]
            parts.append(
                {
                    "type": "input_image",
                    "image_url": image["url"],
                    "detail": image.get("detail", "auto"),
                }
            )
        else:
            raise LLMCtlError(
                "INVALID_ARGUMENT",
                "Unsupported content part for ChatGPT plan requests.",
            )
    return parts


def build_payload(
    request: LLMRequest, config: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    model = request.model or str(config.get("model", ""))
    if not model:
        raise LLMCtlError(
            "INVALID_ARGUMENT", "Select a model with openminion-chatgpt setup."
        )
    names = build_tool_schema_name_map(
        cast(Sequence[ProviderToolSpec], request.tools or []),
        provider_name="openai",
        model_name=model,
    )
    messages = _messages_openai_like(
        request,
        False,
        tool_name_overrides=names.canonical_to_external,
        enable_vision_input=True,
        supports_vision_input=True,
        preserve_tool_call_raw_arguments=True,
    )
    items: list[dict[str, Any]] = []
    calls: dict[str, dict[str, Any]] = {}
    for message in messages:
        role, content = message["role"], message.get("content", "")
        if role == "tool":
            call_id = message.get("tool_call_id", "")
            if not call_id:
                raise LLMCtlError("INVALID_ARGUMENT", "Tool output has no call ID.")
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": content
                    if isinstance(content, str)
                    else json.dumps(content),
                }
            )
            continue
        if content:
            items.append(
                {
                    "role": "developer" if role == "system" else role,
                    "content": response_content(content, role),
                }
            )
        for call in message.get("tool_calls", []):
            function = call["function"]
            item = {
                "type": "function_call",
                "call_id": call["id"],
                "name": function["name"],
                "namespace": TOOL_NAMESPACE,
                "arguments": function["arguments"],
            }
            if not item["call_id"]:
                raise LLMCtlError("INVALID_ARGUMENT", "Tool call has no call ID.")
            if item["call_id"] in calls:
                if calls[item["call_id"]] != item:
                    raise LLMCtlError(
                        "INVALID_ARGUMENT", "Conflicting tool calls share a call ID."
                    )
                continue
            calls[item["call_id"]] = item
            items.append(item)
    payload: dict[str, Any] = {
        "model": model,
        "input": items,
        "store": False,
        "stream": True,
    }
    selected_tools = list(request.tools or [])
    if request.tools:
        selected_tools, choice = select_response_tools(request, names)
        payload["tools"] = [
            {
                "type": "namespace",
                "name": TOOL_NAMESPACE,
                "description": "Tools executed locally by OpenMinion under its permission policy.",
                "tools": [
                    {
                        "type": "function",
                        "name": names.external_name_for(t.name),
                        "description": t.description,
                        "parameters": t.input_schema,
                        "strict": t.strict,
                    }
                    for t in selected_tools
                ],
            }
        ]
        payload["tool_choice"] = choice
    return payload, {names.external_name_for(t.name): t.name for t in selected_tools}


def response_tool_choice(request: LLMRequest, names: Any) -> Any:
    choice = request.tool_choice or "auto"
    if isinstance(choice, dict):
        name = str(choice.get("name") or choice.get("function", {}).get("name") or "")
        if name not in {t.name for t in request.tools or []}:
            raise LLMCtlError(
                "INVALID_ARGUMENT", "Forced tool is not in the request tool set."
            )
        choice = {
            "type": "function",
            "name": names.external_name_for(name),
        }
    return choice


def select_response_tools(
    request: LLMRequest, names: Any
) -> tuple[list[ToolSpec], Any]:
    tools = list(request.tools or [])
    choice = response_tool_choice(request, names)
    if isinstance(choice, dict):
        tools = [
            tool
            for tool in tools
            if names.external_name_for(tool.name) == choice["name"]
        ]
        # A root-level function selector cannot address a namespaced tool.
        # Expose only the selected tool and require its invocation instead.
        choice = "required"
    return tools, choice
