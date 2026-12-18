"""Connect a local ChatGPT plan and launch OpenMinion without an API key."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import webbrowser
from pathlib import Path
from typing import Any

from filelock import Timeout
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from openminion.base.config import OpenMinionConfig
from openminion.modules.llm.errors import LLMCtlError
from openminion.modules.llm.chatgpt import ChatGPTAccounts
from openminion.modules.llm.chatgpt import API_URL, USAGE_URL
from openminion.modules.llm.chatgpt import write_private_json

console = Console()


def configured_provider(root: Path) -> dict[str, Any]:
    path = root / "agents.json"
    if not path.exists():
        raise LLMCtlError(
            "INVALID_ARGUMENT", "No ChatGPT configuration. Run setup first."
        )
    config = OpenMinionConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))
    from dataclasses import asdict
    from openminion.modules.llm.chatgpt import provider_settings

    chatgpt = config.module_configs.get("chatgpt", {})
    if chatgpt.get("enabled") is not True:
        raise LLMCtlError(
            "INVALID_ARGUMENT", "This config does not use ChatGPT plan access."
        )
    return dict(provider_settings(chatgpt, asdict(config.providers.openai)))


def show_accounts(accounts: ChatGPTAccounts) -> None:
    with accounts.storage.lock:
        state = accounts.storage.read()
    table = Table(title="ChatGPT connections")
    for column in ("Active", "Account", "Connection ID", "Status"):
        table.add_column(column)
    for key, item in state["accounts"].items():
        table.add_row(
            "●" if state["active"] == key else "",
            item.get("email") or item["subject"],
            key,
            "Connected" if item.get("access_token") else "Signed out",
        )
    console.print(table)
    if not state["accounts"]:
        console.print("No accounts yet. Run setup to connect.")


def choose_model(accounts: ChatGPTAccounts, account: str, requested: str | None) -> str:
    models = accounts.models(account)
    if not models:
        raise LLMCtlError("AUTH_ERROR", "No models available for this ChatGPT account.")
    if requested:
        if requested not in {m["slug"] for m in models}:
            raise LLMCtlError(
                "INVALID_ARGUMENT",
                "Requested model is not in this account's available catalog.",
            )
        return requested
    table = Table(title="Models available to your ChatGPT account")
    for column in ("#", "Model", "ID"):
        table.add_column(column)
    for index, model in enumerate(models, 1):
        table.add_row(str(index), model["display_name"], model["slug"])
    console.print(table)
    if not sys.stdin.isatty():
        raise LLMCtlError(
            "INVALID_ARGUMENT", "Pass --model MODEL for non-interactive setup."
        )
    selection = Prompt.ask(
        "Choose a model",
        choices=[str(i) for i in range(1, len(models) + 1)],
        default="1",
    )
    return str(models[int(selection) - 1]["slug"])


def save_configuration(
    root: Path, auth_file: Path, model: str, account: str, force: bool = False
) -> Path:
    path = root / "agents.json"
    if path.exists() and not force:
        raise LLMCtlError(
            "INVALID_ARGUMENT",
            "ChatGPT config already exists. Use setup --force to replace only this local profile.",
        )
    payload = {
        "default_agent": "chatgpt",
        "agents": {
            "chatgpt": {
                "name": "chatgpt",
                "provider": "openai",
                "default_channel": "console",
            }
        },
        "providers": {
            "openai": {
                "model": model,
                "base_url": API_URL,
                "timeout_seconds": 120,
                "tool_call_strategy": "native",
            }
        },
        "chatgpt": {"enabled": True, "auth_file": str(auth_file), "account": account},
        "runtime": {"process_mode": "single-process", "daemon_auto_start": False},
        "action_policy": {"mode": "ask"},
    }
    OpenMinionConfig.from_dict(payload)
    write_private_json(path, payload)
    return path


def verify_access(root: Path) -> None:
    from openminion.modules.llm.chatgpt import (
        OpenAIAuthProvider as OpenAIProvider,
    )
    from openminion.modules.llm.schemas import LLMRequest, Message

    config = configured_provider(root)
    provider = OpenAIProvider()
    try:
        with console.status("Checking one direct GPT request…"):
            response = provider.complete(
                LLMRequest(
                    model=config["model"],
                    messages=[
                        Message(
                            role="user",
                            content="Reply with exactly: OpenMinion connected.",
                        )
                    ],
                ),
                config,
            )
        if not response.output_text.strip():
            raise LLMCtlError(
                "PROVIDER_ERROR", "The completed response contained no text."
            )
        console.print(
            "Inference completed · ", response.output_text, style="green", markup=False
        )
        console.print(
            f"Model: {response.model} · tokens: {response.usage.total_tokens or 'unavailable'}"
        )
    finally:
        provider.close()


def launch(root: Path, workspace: Path, prompt: str | None = None) -> int:
    from openminion.cli.main import main as openminion_main

    configured_provider(root)
    console.print("Using ChatGPT plan · manage usage: " + USAGE_URL)
    args = [
        "--home-root",
        str(root),
        "--data-root",
        str(root / "runtime"),
        "--config",
        str(root / "agents.json"),
        "--dir",
        str(workspace),
    ]
    if prompt:
        args += ["run", prompt]
    return int(openminion_main(args) or 0)


def setup(args: argparse.Namespace, root: Path, accounts: ChatGPTAccounts) -> None:
    if (root / "agents.json").exists() and not args.force:
        raise LLMCtlError(
            "INVALID_ARGUMENT",
            "Local ChatGPT config exists; use start, or setup --force to change it.",
        )
    console.print(
        Panel(
            "[bold]OpenMinion + ChatGPT[/bold]\nDirect GPT access using your ChatGPT plan.\nUsage counts toward your plan's limits. You control consent in the browser.",
            border_style="cyan",
        )
    )
    try:
        saved = accounts.selected(args.account)
    except LLMCtlError:
        saved = {}
    account = args.account
    if args.new or not saved.get("access_token"):
        account = accounts.login(
            account=account,
            new=args.new,
            open_browser=not args.no_browser,
            announce=lambda url: console.print(
                "Continue with ChatGPT:\n" + url, markup=False
            ),
        )
    model = choose_model(accounts, account, args.model)
    path = save_configuration(root, accounts.storage.path, model, account, args.force)
    console.print(
        Panel(
            f"[green]Configuration saved[/green]\nModel: {model}\nConfig: {path}\nCredentials are stored separately with owner-only access.",
            border_style="green",
        )
    )
    executable = shlex.quote(str(Path(sys.executable).parent / "openminion-chatgpt"))
    base = f"{executable} --state-dir {shlex.quote(str(root))}"
    console.print(
        "Verify access (one short request):\n" + base + " check", markup=False
    )
    console.print("Start OpenMinion:\n" + base + " start", markup=False)
    if args.check:
        verify_access(root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path.cwd() / ".openminion" / "chatgpt",
        help="Local config/runtime root (credentials remain inside this directory)",
    )
    parser.add_argument(
        "--account", default="", help="Saved connection ID; defaults to active account"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    connect = commands.add_parser(
        "setup", help="Sign in, select a model and create an isolated profile"
    )
    connect.add_argument("--model")
    connect.add_argument("--force", action="store_true")
    connect.add_argument(
        "--check",
        action="store_true",
        help="Send one short inference request after setup",
    )
    connect.add_argument(
        "--new", action="store_true", help="Register an additional account/workspace"
    )
    connect.add_argument("--no-browser", action="store_true")
    login = commands.add_parser("login", help="Continue with ChatGPT")
    login.add_argument("--new", action="store_true")
    login.add_argument("--no-browser", action="store_true")
    commands.add_parser("accounts", help="List saved accounts without exposing tokens")
    select = commands.add_parser("use", help="Select the active saved account")
    select.add_argument("connection_id")
    commands.add_parser(
        "logout", help="Revoke the selected session and remove local tokens"
    )
    commands.add_parser("models", help="Fetch models available to the selected account")
    commands.add_parser("status", help="Show local configuration and connection status")
    commands.add_parser(
        "check", help="Send one short direct GPT request (uses plan quota)"
    )
    commands.add_parser("usage", help="Open ChatGPT usage controls")
    start = commands.add_parser(
        "start", help="Launch the interactive OpenMinion terminal"
    )
    start.add_argument("--workspace", type=Path, default=Path.cwd())
    run = commands.add_parser("run", help="Run one prompt through OpenMinion")
    run.add_argument("prompt")
    run.add_argument("--workspace", type=Path, default=Path.cwd())
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.state_dir.expanduser().resolve()
    try:
        accounts = ChatGPTAccounts(root / "auth" / "accounts.json")
        if args.command == "setup":
            setup(args, root, accounts)
        elif args.command == "login":
            accounts.login(
                account=args.account,
                new=args.new,
                open_browser=not args.no_browser,
                announce=lambda url: console.print(
                    "Continue with ChatGPT:\n" + url, markup=False
                ),
            )
            console.print("ChatGPT account connected.")
        elif args.command in {"accounts", "status"}:
            show_accounts(accounts)
            if args.command == "status":
                console.print("Config: " + str(root / "agents.json"))
                if (root / "agents.json").exists():
                    console.print("Model: " + configured_provider(root)["model"])
                console.print("Usage: " + USAGE_URL)
        elif args.command == "use":
            accounts.select(args.connection_id)
            console.print(
                "Active ChatGPT account updated. Profiles with a pinned account keep that account."
            )
        elif args.command == "logout":
            revoked = accounts.logout(args.account)
            console.print(
                "Signed out. Remote session revoked."
                if revoked
                else "Signed out locally. Remote revocation was not confirmed; disconnect the app in ChatGPT settings."
            )
        elif args.command == "models":
            for item in accounts.models(args.account):
                console.print(item["slug"] + " · " + item["display_name"], markup=False)
        elif args.command == "check":
            verify_access(root)
        elif args.command == "usage":
            webbrowser.open(USAGE_URL)
        elif args.command in {"start", "run"}:
            return launch(
                root,
                args.workspace.expanduser().resolve(),
                getattr(args, "prompt", None),
            )
    except (LLMCtlError, OSError, ValueError, Timeout) as exc:
        console.print("Error: " + str(exc), style="red", markup=False)
        return 1
    except KeyboardInterrupt:
        console.print("\nCancelled. Saved credentials were not printed.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
