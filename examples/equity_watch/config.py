"""Application limits and isolated runtime configuration."""

from dataclasses import dataclass
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / ".openminion" / "equity-watch"
CONNECTOR_CONFIG = REPO_ROOT / ".openminion" / "chatgpt" / "agents.json"
STOCKS = {
    "NVDA": {"company": "NVIDIA", "cik": "1045810"},
    "AAPL": {"company": "Apple", "cik": "320193"},
    "MSFT": {"company": "Microsoft", "cik": "789019"},
    "AMZN": {"company": "Amazon", "cik": "1018724"},
    "TSLA": {"company": "Tesla", "cik": "1318605"},
}


@dataclass(frozen=True)
class Settings:
    root: Path = APP_ROOT
    connector_config: Path = CONNECTOR_CONFIG
    history_days: int = 90
    max_searches: int = 6
    max_reads: int = 12
    max_documents: int = 60
    timeout_seconds: int = 600
    token_budget: int = 300000
    port: int = 8327
    symbol: str = "NVDA"

    def __post_init__(self):
        if self.symbol not in STOCKS:
            raise ValueError("Unsupported stock symbol")

    def runtime_config(self) -> Path:
        if not self.connector_config.exists():
            raise ValueError(
                "Connector configuration not found. Run scripts/chatgpt-local.sh setup."
            )
        saved = json.loads(self.connector_config.read_text())
        connector = saved.get("chatgpt", {})
        if connector.get("enabled") is not True:
            raise ValueError("The ChatGPT subscription connector is not enabled.")
        provider = saved["providers"]["openai"]
        payload = {
            "default_agent": "watcher",
            "providers": {
                "openai": {
                    k: provider[k]
                    for k in (
                        "model",
                        "base_url",
                        "timeout_seconds",
                        "http_connection_reuse_enabled",
                    )
                    if k in provider
                }
            },
            "chatgpt": connector,
            "agents": {
                "watcher": {
                    "name": "watcher",
                    "provider": "openai",
                    "default_channel": "console",
                    "thinking": "minimal",
                }
            },
            "action_policy": {
                "mode": "auto",
                "default_action": "require_confirm",
                "allow_read_only_without_prompt": True,
            },
            "runtime": {
                "memory_enabled": False,
                "agent_loop_tool_result_max_chars": 20000,
                "brain_turn_timeout_seconds": self.timeout_seconds,
                "tool_workspace_root": str(self.root),
                "session_archive_enabled": False,
                "env": {
                    "OPENMINION_BRAIN_MAX_TICKS": "48",
                    "OPENMINION_BRAIN_MAX_TOOL_CALLS": "32",
                    "OPENMINION_BRAIN_MAX_A2A_CALLS": "0",
                    "OPENMINION_BRAIN_MAX_TOTAL_LLM_TOKENS": str(self.token_budget),
                    "OPENMINION_BRAIN_MAX_ELAPSED_MS": str(self.timeout_seconds * 1000),
                },
            },
            "self_improvement": {"enabled": False},
            "brain": {
                "auto_fact_extraction": {"enabled": False},
                "reflection": {"enabled": False},
            },
            "storage": {
                "backend": "sqlite",
                "path": str(self.root / "runtime" / "state.db"),
            },
        }
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / "agents.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        target.chmod(0o600)
        return target
