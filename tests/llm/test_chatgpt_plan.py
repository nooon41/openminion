"""ChatGPT plan OAuth, transport, tool continuation and isolated CLI regressions."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from openminion.base.config import OpenMinionConfig
from openminion.cli.commands import chatgpt as cli
from openminion.modules.llm.errors import LLMCtlError
from openminion.modules.llm.providers.factory import build_runtime_llm_handle
from openminion.modules.llm.providers.openai.chatgpt.provider import (
    OpenAIAuthProvider as OpenAIProvider,
)
from openminion.modules.llm.providers.openai.chatgpt import adapter, auth, oauth
from openminion.modules.llm.providers.openai.chatgpt.constants import (
    API_URL,
    ISSUER,
    SCOPES,
)
from openminion.modules.llm.providers.openai.chatgpt.payloads import build_payload
from openminion.modules.llm.providers.openai.chatgpt.storage import write_private_json
from openminion.modules.llm.providers.transport.client import ProviderHTTPClient
from openminion.modules.llm.schemas import LLMRequest, Message, ToolSpec


@pytest.fixture
def accounts(tmp_path):
    manager = auth.ChatGPTAccounts(tmp_path / "auth" / "accounts.json")
    with manager.storage.lock:
        state = manager.storage.read()
        state["active"] = "oaiapp_test"
        state["accounts"]["oaiapp_test"] = {
            "client_id": "oaiapp_test",
            "subject": "user-test",
            "email": "test@example.test",
            "access_token": "test-access",
            "refresh_token": "test-refresh",
            "scopes": SCOPES.split(),
            "expires_at": time.time() + 3600,
        }
        manager.storage.write(state)
    return manager


def config_for(accounts):
    return {
        "model": "fixture-model",
        "auth_mode": "chatgpt",
        "chatgpt_auth_file": str(accounts.storage.path),
        "base_url": API_URL,
        "http_connection_reuse_enabled": True,
    }


def terminal(output=None):
    return {
        "type": "response.completed",
        "response": {
            "status": "completed",
            "output": output
            or [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": "connected"}],
                }
            ],
            "usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13},
        },
    }


def wire(events):
    return "".join(
        "event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events
    )


def provider_with_events(events, captured):
    def handle(request):
        captured.append(request)
        return httpx.Response(
            200,
            text=wire(events),
            headers={
                "content-type": "text/event-stream",
                "x-request-id": "fixture-request",
            },
        )

    provider = OpenAIProvider()
    provider._chatgpt_client._client = httpx.Client(
        transport=httpx.MockTransport(handle)
    )
    return provider


def test_complete_uses_official_responses_and_subscription(accounts):
    captured = []
    provider = provider_with_events([terminal()], captured)
    try:
        result = provider.complete(
            LLMRequest(
                messages=[
                    Message(role="system", content="Be precise."),
                    Message(role="user", content="hello"),
                ],
                temperature=0.7,
                max_output_tokens=100,
            ),
            config_for(accounts),
        )
        assert result.ok and result.output_text == "connected"
        assert result.usage.total_tokens == 13
        assert result.cost_usd is None
        request = captured[0]
        assert str(request.url) == API_URL + "/responses"
        assert request.headers["authorization"] == "Bearer test-access"
        payload = json.loads(request.content)
        assert payload["store"] is False and payload["stream"] is True
        assert payload["input"][0] == {"role": "developer", "content": "Be precise."}
        assert "temperature" not in payload and "max_output_tokens" not in payload
    finally:
        provider.close()


def test_tools_are_namespaced_and_round_trip_call_ids(accounts):
    tools = [
        ToolSpec(
            name="file.read",
            input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
        ),
        ToolSpec(name="lookup"),
    ]
    request = LLMRequest(
        model="fixture-model",
        messages=[Message(role="user", content="read")],
        tools=tools,
        tool_choice={"name": "file.read"},
    )
    payload, names = build_payload(request, {})
    external = payload["tools"][0]["tools"][0]["name"]
    assert payload["tools"][0]["type"] == "namespace"
    assert "lookup" not in names
    assert len(payload["tools"][0]["tools"]) == 1
    assert payload["tool_choice"] == "required"
    output = [
        {
            "type": "function_call",
            "namespace": "openminion",
            "name": external,
            "call_id": "call-1",
            "arguments": '{"path":"README.md"}',
        }
    ]
    provider = provider_with_events([terminal(output)], [])
    try:
        result = provider.complete(request, config_for(accounts))
        assert result.tool_calls[0].name == "file.read"
        assert result.tool_calls[0].id == "call-1"
        continuation = request.model_copy(
            update={
                "messages": request.messages
                + result.assistant_messages
                + [Message(role="tool", content="file body", tool_call_id="call-1")]
            }
        )
        next_payload, _ = build_payload(continuation, {})
        call, answer = next_payload["input"][-2:]
        assert call["call_id"] == answer["call_id"] == "call-1"
        assert (
            answer["type"] == "function_call_output" and answer["output"] == "file body"
        )
    finally:
        provider.close()


@pytest.mark.parametrize(
    "events,code",
    [
        ([], "PROVIDER_ERROR"),
        (
            [{"type": "response.output_text.delta", "delta": "partial"}],
            "PROVIDER_ERROR",
        ),
        (
            [
                {
                    "type": "response.failed",
                    "response": {
                        "error": {"code": "subscription_sharing_usage_limit_exceeded"}
                    },
                }
            ],
            "RATE_LIMITED",
        ),
        (
            [{"type": "response.incomplete", "response": {"status": "incomplete"}}],
            "PROVIDER_ERROR",
        ),
        ([{"type": "error", "code": "token_expired"}], "AUTH_ERROR"),
    ],
)
def test_failed_or_truncated_stream_never_reports_success(accounts, events, code):
    provider = provider_with_events(events, [])
    try:
        with pytest.raises(LLMCtlError) as caught:
            provider.complete(
                LLMRequest(messages=[Message(role="user", content="hello")]),
                config_for(accounts),
            )
        assert caught.value.code == code
        streamed = list(provider.stream(LLMRequest(), config_for(accounts)))
        assert streamed[-1].type == "error"
        assert not any(e.type == "done" for e in streamed)
    finally:
        provider.close()


@pytest.mark.parametrize(
    "call",
    [
        {"name": "unknown", "call_id": "c", "arguments": "{}"},
        {"name": "lookup", "namespace": "other", "call_id": "c", "arguments": "{}"},
        {"name": "lookup", "call_id": "c", "arguments": "[]"},
        {"name": "lookup", "call_id": "c", "arguments": "{"},
        {"name": "lookup", "arguments": "{}"},
    ],
)
def test_invalid_tool_calls_are_not_executable(call):
    with pytest.raises(LLMCtlError):
        adapter.response_calls(
            {"output": [{"type": "function_call", **call}]}, {"lookup": "lookup"}
        )


def test_streaming_preserves_deltas_tools_and_terminal_usage(accounts):
    provider = provider_with_events(
        [{"type": "response.output_text.delta", "delta": "hello"}, terminal()], []
    )
    try:
        events = list(provider.stream(LLMRequest(), config_for(accounts)))
        assert events[0].delta_text == "hello"
        assert events[-1].type == "done" and events[-1].usage.total_tokens == 13
        assert events[-1].request_id == "fixture-request"
    finally:
        provider.close()


def test_no_token_can_be_forwarded_to_another_endpoint(accounts):
    provider = OpenAIProvider()
    try:
        with pytest.raises(LLMCtlError, match="official OpenAI"):
            provider.complete(
                LLMRequest(),
                {**config_for(accounts), "base_url": "https://example.test/v1"},
            )
    finally:
        provider.close()


def test_private_storage_and_logout_preserve_registration(accounts, monkeypatch):
    assert accounts.storage.path.stat().st_mode & 0o777 == 0o600
    before = accounts.storage.read()
    requests = []

    def fake(method, url, **kwargs):
        requests.append((method, url, kwargs))
        return {"revocation_endpoint": ISSUER + "/revoke"} if method == "GET" else {}

    monkeypatch.setattr(auth, "request_json", fake)
    assert accounts.logout()
    after = accounts.storage.read()
    assert after["host_id"] == before["host_id"]
    assert after["accounts"]["oaiapp_test"]["subject"] == "user-test"
    assert "access_token" not in after["accounts"]["oaiapp_test"]
    assert requests[-1][2]["data"]["token"] == "test-refresh"
    with pytest.raises(LLMCtlError):
        accounts.access_token()


def test_refresh_serializes_rotating_tokens_across_instances(accounts, monkeypatch):
    state = accounts.storage.read()
    state["accounts"]["oaiapp_test"]["expires_at"] = 1
    accounts.storage.write(state)
    requests = []

    def refresh(method, url, **kwargs):
        requests.append(kwargs["data"])
        time.sleep(0.02)
        return {
            "access_token": "renewed",
            "refresh_token": "rotated",
            "token_type": "Bearer",
            "expires_in": 3600,
        }

    monkeypatch.setattr(auth, "request_json", refresh)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: auth.ChatGPTAccounts(accounts.storage.path).access_token(),
                range(4),
            )
        )
    assert results == ["renewed"] * 4
    assert len(requests) == 1 and requests[0]["client_id"] == "oaiapp_test"
    assert accounts.selected()["refresh_token"] == "rotated"
    assert accounts.selected()["scopes"] == SCOPES.split()


def test_missing_plan_consent_rejects_tokens():
    with pytest.raises(LLMCtlError, match="not authorized"):
        auth.token_record(
            {
                "scope": "openid email",
                "access_token": "x",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
            {},
        )


def test_signature_audience_nonce_and_identity_are_verified(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk["kid"] = "test-key"

    def fake(method, url, **kwargs):
        return (
            {"issuer": ISSUER, "jwks_uri": ISSUER + "/jwks"}
            if url == auth.DISCOVERY_URL
            else {"keys": [jwk]}
        )

    monkeypatch.setattr(auth, "request_json", fake)
    claims = {
        "iss": ISSUER,
        "aud": "oaiapp_test",
        "sub": "user",
        "exp": time.time() + 300,
        "nonce": "nonce",
    }
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test-key"})
    assert auth.validate_identity(token, "oaiapp_test", "nonce")["sub"] == "user"
    for client, nonce in [("other", "nonce"), ("oaiapp_test", "other")]:
        with pytest.raises(LLMCtlError):
            auth.validate_identity(token, client, nonce)
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    forged = jwt.encode(
        claims, wrong_key, algorithm="RS256", headers={"kid": "test-key"}
    )
    with pytest.raises(LLMCtlError):
        auth.validate_identity(forged, "oaiapp_test", "nonce")


def test_login_loopback_pkce_and_stable_registration(tmp_path, monkeypatch):
    manager = auth.ChatGPTAccounts(tmp_path / "auth" / "accounts.json")
    pending = {}
    token_requests = []
    clients = []

    def announce(url):
        params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        pending.update(params)
        clients.append(params["client_id"])

        def callback():
            with httpx.Client(trust_env=False) as client:
                wrong = client.get(
                    params["redirect_uri"], params={"state": "wrong", "code": "no"}
                )
                assert wrong.status_code == 400
                valid = client.get(
                    params["redirect_uri"],
                    params={
                        "state": params["state"],
                        "code": "code",
                        "client_id": "oaiapp_test",
                    },
                )
                assert valid.status_code == 200

        thread = threading.Thread(target=callback)
        thread.start()

    def exchange(method, url, **kwargs):
        token_requests.append(kwargs["data"])
        assert kwargs["data"]["redirect_uri"] == pending["redirect_uri"]
        digest = (
            oauth.urlsafe_b64encode(
                oauth.hashlib.sha256(kwargs["data"]["code_verifier"].encode()).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        assert digest == pending["code_challenge"]
        return {
            "access_token": "access",
            "refresh_token": "refresh",
            "id_token": "signed",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": SCOPES,
        }

    monkeypatch.setattr(auth, "request_json", exchange)
    monkeypatch.setattr(
        auth,
        "validate_identity",
        lambda token, client, nonce: (
            {"sub": "verified", "email": "test@example.test"}
            if nonce == pending["nonce"]
            else {}
        ),
    )
    first = manager.login(announce=announce, open_browser=False, timeout=5)
    host = manager.storage.read()["host_id"]
    second = manager.login(announce=announce, open_browser=False, timeout=5)
    assert first == second == "oaiapp_test"
    assert clients == ["dynamic_agent_client", "oaiapp_test"]
    assert manager.storage.read()["host_id"] == host
    assert len(token_requests) == 2


def test_configuration_roundtrip_and_factory_need_no_api_key(tmp_path, accounts):
    path = cli.save_configuration(
        tmp_path, accounts.storage.path, "fixture-model", "", False
    )
    config = OpenMinionConfig.from_dict(json.loads(path.read_text()))
    assert config.module_configs["chatgpt"]["enabled"] is True
    assert config.to_dict()["chatgpt"]["auth_file"] == str(accounts.storage.path)
    import logging

    runtime = build_runtime_llm_handle(config, logging.getLogger("test"))
    try:
        assert runtime.provider_retry_max_attempts == 1
        assert runtime.model == "fixture-model"
    finally:
        runtime.close()
    with pytest.raises(LLMCtlError, match="already exists"):
        cli.save_configuration(tmp_path, accounts.storage.path, "other", "", False)


def test_status_never_prints_tokens(tmp_path, accounts, capsys):
    root = tmp_path / "local"
    root.mkdir()
    write_private_json(root / "auth" / "accounts.json", accounts.storage.read())
    assert cli.main(["--state-dir", str(root), "status"]) == 0
    output = capsys.readouterr().out
    assert "test-access" not in output and "test-refresh" not in output
    assert "test@example.test" in output


def test_runtime_client_uses_chatgpt_adapter_without_api_key(
    tmp_path, accounts, monkeypatch
):
    import logging

    captured = []

    def handle(request):
        captured.append(request)
        return httpx.Response(
            200, text=wire([terminal()]), headers={"content-type": "text/event-stream"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(ProviderHTTPClient, "_get_client", lambda self: client)
    path = cli.save_configuration(
        tmp_path, accounts.storage.path, "fixture-model", "", False
    )
    runtime = build_runtime_llm_handle(
        OpenMinionConfig.from_dict(json.loads(path.read_text())),
        logging.getLogger("test"),
    )
    try:
        result = runtime.client.complete(
            messages=[{"role": "user", "content": "hello"}]
        )
        assert result.ok and result.output_text == "connected"
        assert str(captured[0].url).endswith("/responses")
    finally:
        runtime.close()
        client.close()


def test_no_secret_file_can_be_read_through_symlink(tmp_path):
    target = tmp_path / "target.json"
    write_private_json(target, {"version": 1, "accounts": {}})
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(LLMCtlError, match="symlink"):
        auth.ChatGPTAccounts(link).storage.read()


def test_credentials_with_public_permissions_are_rejected(accounts):
    if os.name != "posix":
        pytest.skip("POSIX permissions")
    accounts.storage.path.chmod(0o644)
    with pytest.raises(LLMCtlError, match="owner-only"):
        accounts.selected()


def test_sdk_agent_runs_through_subscription_provider(tmp_path, accounts, monkeypatch):
    from openminion import Agent, APIRuntime

    captured = []

    def handle(request):
        captured.append(request)
        return httpx.Response(
            200, text=wire([terminal()]), headers={"content-type": "text/event-stream"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(ProviderHTTPClient, "_get_client", lambda self: client)
    path = cli.save_configuration(
        tmp_path, accounts.storage.path, "fixture-model", "", False
    )
    raw = json.loads(path.read_text())
    raw["runtime"] = {"process_mode": "single-process", "daemon_auto_start": False}
    write_private_json(path, raw)
    runtime = APIRuntime.from_config_path(
        str(path), home_root=tmp_path, data_root=tmp_path / "runtime"
    )
    try:
        with Agent(runtime=runtime, tools=[], session_id="chatgpt-sdk") as agent:
            result = agent.run("hello", timeout_seconds=10)
        assert result.run_state == "completed"
        assert "connected" in result.text
        assert captured and all(str(r.url).endswith("/responses") for r in captured)
    finally:
        runtime.close()
        client.close()


def test_sparse_completion_retains_streamed_text(accounts):
    sparse = {
        "type": "response.completed",
        "response": {"status": "completed", "output": []},
    }
    provider = provider_with_events(
        [
            {"type": "response.output_text.delta", "delta": "con"},
            {"type": "response.output_text.delta", "delta": "nected"},
            sparse,
        ],
        [],
    )
    try:
        result = provider.complete(LLMRequest(), config_for(accounts))
        assert result.output_text == "connected" and result.ok
    finally:
        provider.close()


def test_sparse_completion_retains_finished_function_items(accounts):
    call = {
        "type": "function_call",
        "namespace": "openminion",
        "name": "lookup",
        "call_id": "call-sparse",
        "arguments": '{"id":1}',
    }
    events = [
        {"type": "response.output_item.done", "output_index": 0, "item": call},
        {
            "type": "response.completed",
            "response": {"status": "completed", "output": []},
        },
    ]
    provider = provider_with_events(events, [])
    try:
        result = provider.complete(
            LLMRequest(tools=[ToolSpec(name="lookup")]), config_for(accounts)
        )
        assert result.tool_calls[0].id == "call-sparse"
        assert result.tool_calls[0].arguments == {"id": 1}
    finally:
        provider.close()


def test_sparse_failed_completion_does_not_release_tools():
    call = {
        "type": "function_call",
        "name": "lookup",
        "call_id": "blocked",
        "arguments": "{}",
    }
    events = [
        {"type": "response.output_item.done", "output_index": 0, "item": call},
        {
            "type": "response.failed",
            "response": {
                "error": {"code": "subscription_sharing_usage_limit_exceeded"}
            },
        },
    ]
    observed = []
    with pytest.raises(LLMCtlError):
        for event in adapter.translate_events(events, {"lookup": "lookup"}, {}):
            observed.append(event)
    assert not observed


def test_onboarding_recognizes_subscription_without_an_api_key(tmp_path, accounts):
    from openminion.base.config.env import EnvironmentConfig
    from openminion.services.bootstrap.onboarding import (
        OnboardingInspectionRequest,
        OnboardingStatusService,
    )

    path = cli.save_configuration(
        tmp_path, accounts.storage.path, "fixture-model", "", False
    )
    result = OnboardingStatusService().inspect(
        OnboardingInspectionRequest(
            config_path=path,
            config_arg=str(path),
            home_root=tmp_path,
            data_root=tmp_path / "runtime",
            env=EnvironmentConfig.from_sources(process_env={}, runtime_env={}),
        )
    )
    assert result.can_continue, result
    assert result.credentials_ready
    state = accounts.storage.read()
    state["accounts"]["oaiapp_test"].pop("access_token")
    accounts.storage.write(state)
    result = OnboardingStatusService().inspect(
        OnboardingInspectionRequest(
            config_path=path,
            config_arg=str(path),
            home_root=tmp_path,
            data_root=tmp_path / "runtime",
            env=EnvironmentConfig.from_sources(process_env={}, runtime_env={}),
        )
    )
    assert not result.can_continue
