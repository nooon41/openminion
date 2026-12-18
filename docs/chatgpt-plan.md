# GPT through your ChatGPT plan

This local integration calls the public OpenAI Responses API directly. It does
not launch Codex, reuse Codex credentials, scrape ChatGPT, or use a paid API key.
It registers **OpenMinion Local** through the official Sign in with ChatGPT flow.
The models and usage available depend on the account and workspace you authorize.

## Start on this Mac

Double-click `scripts/OpenMinion ChatGPT.command` in Finder. On first launch:

1. Continue with ChatGPT in your browser and authorize plan usage.
2. Choose a model from the live catalog for your account.
3. Let the short connection check finish, then use the OpenMinion terminal.

The connection check sends one small request and consumes plan quota. Requests
from OpenMinion also count toward your plan. Access is confirmed only by a
completed inference request, not by sign-in or a populated model list.

From a terminal in this checkout:

```bash
./scripts/chatgpt-local.sh setup --check
./scripts/chatgpt-local.sh start
./scripts/chatgpt-local.sh run 'Describe what you can do in this workspace.'
```

To work in a different directory:

```bash
./scripts/chatgpt-local.sh start --workspace /absolute/path/to/project
```

An explicit workspace grants that directory to OpenMinion under its existing
policy. The generated profile uses Ask mode. Host execution and approvals remain
controlled by OpenMinion; this adapter does not execute model tool calls itself.
The source checkout is based on published 0.1.10; upstream issues still apply.

## Accounts and models

```bash
./scripts/chatgpt-local.sh status
./scripts/chatgpt-local.sh accounts
./scripts/chatgpt-local.sh models
./scripts/chatgpt-local.sh login --new
./scripts/chatgpt-local.sh use oaiapp_YOUR_CONNECTION_ID
./scripts/chatgpt-local.sh setup --force --model MODEL_FROM_CATALOG
./scripts/chatgpt-local.sh check
./scripts/chatgpt-local.sh usage
./scripts/chatgpt-local.sh logout
```

`use` changes the active connection. A profile created with an explicit
`--account` remains pinned to it; other profiles follow the active connection.
Use global options before the command:

```bash
.venv/bin/openminion-chatgpt --state-dir /absolute/path/to/local-state \
  --account oaiapp_YOUR_CONNECTION_ID setup --model MODEL_FROM_CATALOG
```

`login --no-browser` prints a sign-in URL for you to open on this same computer.
The callback listener accepts only a matching, fresh state at a loopback address.
An unsuccessful sign-in does not replace the active account.

## Local files

The launcher keeps everything under the ignored `.openminion/chatgpt/` directory:

- `agents.json`: generated configuration, with no tokens;
- `auth/accounts.json`: private account registrations and renewable credentials;
- `auth/accounts.json.lock`: cross-process refresh lock;
- `runtime/`: OpenMinion databases, logs and generated artifacts.

On macOS, credentials are atomically written with mode `0600`, and newly created
credential directories use mode `0700`. Do not share this state directory or
include it in commits. `logout` attempts remote revocation, clears local tokens,
and retains the registration/host identity for reconnection. If remote revocation
cannot be confirmed, it says so; disconnect the app in ChatGPT settings.

For an existing OpenAI agent configuration, keep its provider/model settings and
add this optional section, using the absolute path to your connected account file:

```json
{
  "chatgpt": {
    "enabled": true,
    "auth_file": "/absolute/path/to/.openminion/chatgpt/auth/accounts.json",
    "account": ""
  }
}
```

The section applies to OpenAI profiles in that configuration. Keep API-key
profiles in a separate configuration. Other providers continue to use their
existing authentication. `enabled: false` leaves API-key behavior unchanged.

## Protocol and current limits

- Requests use `https://api.openai.com/v1/responses`, `store: false`, and SSE.
- Full supplied history is sent on every request; no server conversation IDs.
- The installation now uses OpenMinion 0.1.14 brain/context code without the
  earlier local continuity, 16,000-token context-cap, or research-stall patches.
  Only subscription integration is retained so upstream behavior can be tested.
- System instructions are translated to developer messages.
- Function tools are namespaced, with reversible provider-safe names and preserved
  call IDs. OpenMinion continues to enforce its tool policy and approvals.
- Forced tool calls expose only the selected function with `tool_choice: required`,
  so structured responses such as research synthesis work inside the namespace.
- Text and image history use the existing OpenMinion content conversion.
- Unsupported subscription parameters such as temperature and output-token caps
  are omitted; do not treat an OpenMinion output cap as a spending guarantee.
- Usage is read from provider responses; unknown cost is not reported as zero.
- Failed, incomplete and interrupted responses fail the turn. Subscription limits
  are surfaced as rate-limit errors with a link to ChatGPT usage settings.
- Automatic inference retries are disabled for this route.
- Hosted image generation, file search, Code Interpreter, hosted MCP and tool search
  are not exposed by this provider. OpenMinion's local tools remain separate.
- Native Windows credential permissions and interactive acceptance are unverified.

Local regression tests cover OAuth/PKCE callbacks, ID-token validation, serialized
refresh, credential permissions, model request shaping, tool continuation,
stream failures, configuration round-tripping and the internal runtime client.
A real account/browser sign-in and a completed live GPT request are still required
on the user's machine before claiming subscription access works for that account.

## Development

```bash
uv venv --python 3.11 .venv
uv pip install -e '.[dev]'
.venv/bin/python -m pytest -q tests/llm/test_chatgpt_plan.py
```

Official protocol references:

- [Registration and sign-in](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)
- [Accounts and token renewal](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)
- [Models and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)
- [Preview limitations](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
