"""Stream Responses through OpenMinion's existing transport and error contracts."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Iterator
from typing import Any

from openminion.modules.llm.contracts.adapter import (
    ProviderAdapterResult,
    adapter_result_to_llm_response,
)
from openminion.modules.llm.errors import LLMCtlError
from openminion.modules.llm.schemas import (
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    ResponseError,
    ToolCall,
    UsageInfo,
)
from ...message_payloads import _resolve_timeout_seconds
from ...transport.client import ProviderHTTPClient
from ...transport.sse import iter_sse_post_lines
from .auth import ChatGPTAccounts
from .constants import API_URL, TOOL_NAMESPACE, USAGE_URL
from .payloads import build_payload


def decode_sse(lines: Iterable[str]) -> Iterator[dict[str, Any]]:
    data: list[str] = []
    for line in lines:
        if line == "":
            if data:
                yield decode_event("\n".join(data))
                data.clear()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        yield decode_event("\n".join(data))


def decode_event(data: str) -> dict[str, Any]:
    if data == "[DONE]":
        return {"type": "transport.done"}
    try:
        event = json.loads(data)
    except ValueError as exc:
        raise LLMCtlError(
            "PROVIDER_ERROR", "Malformed Responses stream event."
        ) from exc
    if not isinstance(event, dict):
        raise LLMCtlError("PROVIDER_ERROR", "Responses stream event must be an object.")
    return event


def response_usage(response: dict[str, Any]) -> UsageInfo:
    usage = response.get("usage") or {}
    return UsageInfo(
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        total_tokens=usage.get("total_tokens"),
        total_source="provider" if usage.get("total_tokens") is not None else None,
        cached_tokens=(usage.get("input_tokens_details") or {}).get("cached_tokens"),
        reasoning_tokens=(usage.get("output_tokens_details") or {}).get(
            "reasoning_tokens"
        ),
    )


def response_calls(response: dict[str, Any], names: dict[str, str]) -> list[ToolCall]:
    calls = []
    seen = set()
    for item in response.get("output", []):
        if item.get("type") != "function_call":
            continue
        name = str(item.get("name", ""))
        if item.get("namespace") not in {None, "", TOOL_NAMESPACE} or name not in names:
            raise LLMCtlError(
                "PROVIDER_ERROR",
                "ChatGPT returned a tool outside the request tool set.",
            )
        call_id = str(item.get("call_id", ""))
        if not call_id or call_id in seen:
            raise LLMCtlError(
                "PROVIDER_ERROR",
                "ChatGPT returned a missing or duplicate tool call ID.",
            )
        seen.add(call_id)
        raw = item.get("arguments", "")
        try:
            arguments = json.loads(raw)
        except (ValueError, TypeError) as exc:
            raise LLMCtlError(
                "PROVIDER_ERROR", "ChatGPT returned malformed tool arguments."
            ) from exc
        if not isinstance(arguments, dict):
            raise LLMCtlError(
                "PROVIDER_ERROR", "ChatGPT tool arguments must be an object."
            )
        calls.append(
            ToolCall(
                id=call_id,
                name=names[name],
                arguments=arguments,
                raw_arguments=raw,
                status="parsed",
            )
        )
    return calls


def response_failure(event: dict[str, Any]) -> LLMCtlError:
    response = event.get("response") or {}
    error = response.get("error") or event.get("error") or event
    code = str(error.get("code", "unknown_error"))
    details = {"provider": "openai", "category": code}
    if code in {
        "subscription_sharing_usage_limit_exceeded",
        "subscription_sharing_usage_unavailable",
        "rate_limit_exceeded",
    }:
        return LLMCtlError(
            "RATE_LIMITED",
            "ChatGPT plan usage is unavailable or its limit was reached. Manage usage: "
            + USAGE_URL,
            details,
        )
    if code in {
        "invalid_api_key",
        "invalid_token",
        "token_expired",
        "insufficient_scope",
    }:
        return LLMCtlError(
            "AUTH_ERROR",
            "ChatGPT access expired or was revoked. Run openminion-chatgpt login.",
            details,
        )
    return LLMCtlError(
        "PROVIDER_ERROR", f"ChatGPT response did not complete ({code}).", details
    )


def stream(
    request: LLMRequest, config: dict[str, Any], client: ProviderHTTPClient
) -> Iterator[LLMStreamEvent]:
    lines = None
    try:
        if str(config.get("base_url") or API_URL).rstrip("/") != API_URL:
            raise LLMCtlError(
                "INVALID_ARGUMENT",
                "ChatGPT credentials may only be sent to the official OpenAI API.",
            )
        payload, names = build_payload(request, config)
        token = ChatGPTAccounts.from_config(config).access_token(
            str(config.get("chatgpt_account", ""))
        )
        response_metadata: dict[str, str] = {}
        lines = iter_sse_post_lines(
            url=API_URL + "/responses",
            payload=payload,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            timeout_seconds=_resolve_timeout_seconds(config, metadata=request.metadata),
            provider_name="openai",
            trace_metadata=request.metadata,
            env=config.get("__env__"),
            http_client=client,
            response_metadata=response_metadata,
            telemetryctl=config.get("telemetryctl"),
        )
        yield from translate_events(decode_sse(lines), names, response_metadata)
    except LLMCtlError as exc:
        yield LLMStreamEvent(
            type="error",
            error=ResponseError(
                code=exc.code, message=exc.message, details=exc.details
            ),
        )
    finally:
        if lines is not None:
            close = getattr(lines, "close", None)
            if close is not None:
                close()


def translate_events(
    events: Iterable[dict[str, Any]], names: dict[str, str], metadata: dict[str, str]
) -> Iterator[LLMStreamEvent]:
    output_items: dict[int, dict[str, Any]] = {}
    text_deltas: list[str] = []
    for event in events:
        kind = event.get("type")
        if kind == "response.output_text.delta":
            text_deltas.append(str(event.get("delta", "")))
            yield LLMStreamEvent(
                type="delta",
                delta_text=str(event.get("delta", "")),
                request_id=metadata.get("request_id"),
            )
        elif kind in {"response.output_item.added", "response.output_item.done"}:
            item = event.get("item")
            if isinstance(item, dict):
                output_items[int(event["output_index"])] = dict(item)
        elif kind == "response.function_call_arguments.done":
            index = int(event["output_index"])
            if index in output_items:
                output_items[index]["arguments"] = event.get("arguments", "")
        elif kind in {"response.failed", "response.incomplete", "error"}:
            raise response_failure(event)
        elif kind == "response.completed":
            response = dict(event.get("response") or {})
            if not response.get("output"):
                response["output"] = [output_items[i] for i in sorted(output_items)]
            if text_deltas and not any(
                item.get("type") == "message" for item in response["output"]
            ):
                response["output"].append(
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {"type": "output_text", "text": "".join(text_deltas)}
                        ],
                    }
                )
            if response.get("status") != "completed":
                raise response_failure(event)
            calls = response_calls(response, names)
            for call in calls:
                yield LLMStreamEvent(type="delta", tool_call=call)
            yield LLMStreamEvent(
                type="done",
                finish_reason="tool_calls" if calls else "stop",
                usage=response_usage(response),
                request_id=metadata.get("request_id"),
                provider_raw=response,
            )
            return
    raise LLMCtlError(
        "PROVIDER_ERROR",
        "ChatGPT stream ended without response.completed; the turn failed.",
    )


def complete(
    request: LLMRequest, config: dict[str, Any], client: ProviderHTTPClient
) -> LLMResponse:
    started = time.perf_counter()
    terminal = None
    for event in stream(request, config, client):
        if event.error:
            raise LLMCtlError(
                event.error.code, event.error.message, event.error.details
            )
        if event.type == "done":
            terminal = event
    if terminal is None:
        raise LLMCtlError("PROVIDER_ERROR", "ChatGPT did not complete the response.")
    raw = terminal.provider_raw or {}
    text = "".join(
        str(
            part.get("refusal", "")
            if part.get("type") == "refusal"
            else part.get("text", "")
        )
        for item in raw.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
        if part.get("type") in {"output_text", "refusal"}
    )
    calls = response_calls(raw, build_payload(request, config)[1])
    if not text and not calls:
        raise LLMCtlError(
            "EMPTY_PAYLOAD", "ChatGPT completed without text or tool calls."
        )
    return adapter_result_to_llm_response(
        ProviderAdapterResult(
            provider="openai",
            model=request.model or str(config["model"]),
            output_text=text,
            tool_calls=calls,
            usage=terminal.usage or UsageInfo(),
            latency_ms=int((time.perf_counter() - started) * 1000),
            finish_reason=terminal.finish_reason or "stop",
            provider_raw=raw,
            normalization_meta={
                "adapter": "chatgpt_responses",
                "auth_mode": "chatgpt",
                "billing": "chatgpt_plan",
            },
        )
    )
