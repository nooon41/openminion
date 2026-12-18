"""Local application service and bounded background investigations."""

from dataclasses import replace
from datetime import date, timedelta
import threading
import time

from openminion import ProviderError, __version__

from .config import STOCKS, Settings
from .investigate import investigate
from .market import PriceHistory
from .sources import FixtureSources, LiveSources
from .store import Store, now


class Application:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = Store(settings.root / "news.sqlite")
        self.lock = threading.Lock()
        self.activity = []
        self.activity_lock = threading.Lock()
        self.prices = PriceHistory()
        FixtureSources(self.store, settings, self.log).collect()

    def log(self, stage, detail):
        with self.activity_lock:
            self.activity.append({"at": now(), "stage": stage, **detail})
            self.activity = self.activity[-150:]

    def state(self, mode, symbol=None):
        symbol = symbol or self.settings.symbol
        if symbol not in STOCKS:
            raise ValueError("Unsupported stock symbol")
        company = (
            STOCKS[symbol]["company"] if mode == "live" else "Aster Compute (fictional)"
        )
        with self.activity_lock:
            activity = [
                item
                for item in self.activity
                if item.get("mode", mode) == mode
                and (mode == "demo" or item.get("symbol", "NVDA") == symbol)
            ]
        documents = self.store.documents(company, mode)
        runs = self.store.runs(company, mode)
        events = self.store.events(company, mode)
        if not activity and runs:
            activity = runs[0]["payload"].get("activity", [])
        return {
            "mode": mode,
            "company": company,
            "symbol": symbol,
            "stocks": [
                {"symbol": key, "company": value["company"]}
                for key, value in STOCKS.items()
            ],
            "sdk_version": __version__,
            "backend": "ChatGPT subscription connector",
            "connector_configured": self.settings.connector_config.exists(),
            "busy": self.lock.locked(),
            "history_days": self.settings.history_days,
            "events": events,
            "daily_briefs": self.store.daily_briefs(company, mode),
            "chart_events": [
                event for event in events if event.get("chart_eligible") is True
            ],
            "documents": [
                {
                    k: d[k]
                    for k in (
                        "id",
                        "url",
                        "title",
                        "published",
                        "kind",
                        "processed",
                        "error",
                    )
                }
                for d in documents
            ],
            "runs": runs,
            "activity": activity,
        }

    def start(self, mode, action="investigate", symbol=None, day=None):
        if mode not in {"demo", "live"} or action not in {
            "investigate",
            "collect",
            "daily",
        }:
            raise ValueError("Unknown mode or action")
        if action == "daily" and (
            not isinstance(day, str) or date.fromisoformat(day).isoformat() != day
        ):
            raise ValueError("Choose a valid daily-brief date in YYYY-MM-DD format")
        settings = replace(self.settings, symbol=symbol or self.settings.symbol)
        if not self.lock.acquire(blocking=False):
            raise ValueError("An investigation is already running")
        company = (
            STOCKS[settings.symbol]["company"]
            if mode == "live"
            else "Aster Compute (fictional)"
        )
        run_id = self.store.start_run(company, mode)
        thread = threading.Thread(
            target=self._work, args=(mode, action, run_id, settings, day), daemon=True
        )
        thread.start()
        return run_id

    def _work(self, mode, action, run_id, settings, day=None):
        payload = {
            "action": action,
            "day": day,
            "sdk_version": __version__,
            "results": [],
            "errors": [],
            "activity": [],
        }

        def run_log(stage, detail):
            payload["activity"].append({"at": now(), "stage": stage, **detail})
            self.log(
                stage,
                {"mode": mode, "symbol": settings.symbol, "run_id": run_id, **detail},
            )

        sources = (
            LiveSources(self.store, settings, run_log)
            if mode == "live"
            else FixtureSources(self.store, settings, run_log)
        )
        started = time.monotonic()
        try:
            run_log("started", {"mode": mode, "action": action, "run_id": run_id})
            sources.collect()
            documents = self.store.documents(sources.company, mode)
            if not documents:
                raise ValueError(
                    "No documents could be collected. Check source errors."
                )
            if action == "collect":
                self.store.finish_run(
                    run_id, "collected", {**payload, "documents": len(documents)}
                )
                return
            if action == "daily":
                if not any(document["published"][:10] == day for document in documents):
                    raise ValueError(
                        "No archived publications for this date. Choose a source date; historical coverage is partial."
                    )
                brief, evidence = investigate(
                    self.store, sources, settings, None, run_id, run_log, day=day
                )
                self.store.save_daily_brief(run_id, sources.company, mode, brief)
                payload["results"].append({"daily_brief": brief, "evidence": evidence})
                self.store.finish_run(
                    run_id,
                    "completed",
                    {
                        **payload,
                        "duration_seconds": round(time.monotonic() - started, 2),
                    },
                )
                return
            cutoff = (date.today() - timedelta(days=settings.history_days)).isoformat()
            pending = [
                d
                for d in documents
                if not d["processed"]
                and not d["error"]
                and d["published"]
                and (mode == "demo" or d["published"][:10] >= cutoff)
            ]
            targets = pending[:1]
            if not targets:
                self.store.finish_run(run_id, "nothing_new", payload)
                return
            for target in targets:
                run_log(
                    "investigating",
                    {"title": target["title"], "document_id": target["id"]},
                )
                analysis, evidence = investigate(
                    self.store, sources, settings, target, run_id, run_log
                )
                self.store.save_analysis(
                    run_id, sources.company, mode, analysis, [target["id"]]
                )
                payload["results"].append({"analysis": analysis, "evidence": evidence})
            self.store.finish_run(
                run_id,
                "completed",
                {**payload, "duration_seconds": round(time.monotonic() - started, 2)},
            )
        except Exception as exc:
            # Keep background failures visible; no model-free verdict replaces them.
            error = {"type": type(exc).__name__, "message": str(exc)[:1000]}
            if isinstance(exc, ProviderError) and exc.code == "AUTH_ERROR":
                error["message"] = (
                    "Subscription sign-in needs attention. Run ./scripts/chatgpt-local.sh login and retry the investigation. "
                    + error["message"]
                )
            payload["errors"].append(error)
            run_log("failed", error)
            self.store.finish_run(run_id, "failed", payload)
        finally:
            self.lock.release()
