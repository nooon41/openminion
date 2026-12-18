"""Grounding, persistence and source-boundary checks for the news example."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from examples.equity_watch.app import Application
from examples.equity_watch.config import Settings
from examples.equity_watch.investigate import validate_analysis
from examples.equity_watch.models import Evidence, Investigation
from examples.equity_watch.sources import (
    FixtureSources,
    SourceError,
    parse_feed,
    validate_url,
)
from examples.equity_watch.store import Store


@pytest.fixture
def corpus(tmp_path):
    settings = Settings(root=tmp_path)
    store = Store(tmp_path / "news.sqlite")
    sources = FixtureSources(store, settings, lambda *_: None)
    sources.collect()
    docs = {
        Path(d["url"]).name: d for d in store.documents(sources.company, sources.mode)
    }
    return store, sources, docs


def analysis_for(sources, docs):
    target, company = docs["cancellation"], docs["december-update"]
    return Investigation.model_validate(
        {
            "company": sources.company,
            "overview": "Учебное расследование с проверкой происхождения доказательств.",
            "limitations": ["Синтетический корпус."],
            "events": [
                {
                    "title": "Слух об отмене заказа требует проверки",
                    "event_date": "2026-12-17",
                    "topic": "Заказы",
                    "summary": "Проверяется сообщение об отмене заказа компании.",
                    "price_relevance": {
                        "materiality": "medium",
                        "novelty": "update",
                        "mechanism": "Shipment delays may shift revenue into a later quarter; the disclosed schedule changes the previous delivery outlook.",
                        "claim_indexes": [0],
                    },
                    "context_change": "Новая публикация требует проверки по предыдущим сообщениям.",
                    "short_term": "Реакция рынка неизвестна.",
                    "long_term": "Долгосрочные последствия неизвестны.",
                    "uncertainties": ["Причина слуха неизвестна."],
                    "watch_next": ["Проверить заказчика."],
                    "claims": [
                        {
                            "text": "Поставки сдвинуты на февраль.",
                            "status": "corroborated",
                            "explanation": "Две публикации.",
                            "evidence": [
                                {
                                    "document_id": target["id"],
                                    "quote": "The cancellation claim is disputed.",
                                    "relation": "context",
                                    "origin": "rumor",
                                    "origin_basis": "Данные исходной публикации.",
                                },
                                {
                                    "document_id": company["id"],
                                    "quote": "Initial shipments from the new assembly line are now expected in February 2027, rather than December 2026.",
                                    "relation": "supports",
                                    "origin": "company",
                                    "origin_basis": "Заявление компании.",
                                },
                            ],
                        }
                    ],
                }
            ],
        }
    )


def validate(corpus, analysis, reads=None, searches=None):
    store, sources, docs = corpus
    return validate_analysis(
        analysis,
        store,
        reads if reads is not None else {d["id"] for d in docs.values()},
        searches if searches is not None else [{"query": "confirmation", "items": []}],
        sources.company,
        sources.mode,
        docs["cancellation"]["id"],
        set(),
    )


def test_press_release_copies_do_not_become_independent(corpus):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    analysis.events[0].claims[0].evidence.append(
        Evidence(
            **{
                "document_id": docs["aster-update"]["id"],
                "quote": "The company lowered its annual revenue outlook from $120 million to $105 million.",
                "relation": "supports",
                "origin": "invented-independent-origin",
                "origin_basis": "Different website.",
            }
        )
    )
    analysis = Investigation.model_validate(analysis.model_dump())
    result = validate(corpus, analysis)
    assert result["events"][0]["claims"][0]["status"] == "single_source"


def test_fabricated_quote_and_unread_source_are_rejected(corpus):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    analysis.events[0].claims[0].evidence[
        0
    ].quote = "This sentence was never in the source."
    with pytest.raises(ValueError, match="Quote not found"):
        validate(corpus, analysis)
    analysis = analysis_for(sources, docs)
    with pytest.raises(ValueError, match="not read"):
        validate(corpus, analysis, {docs["cancellation"]["id"]})


def test_alternative_search_is_mandatory(corpus):
    _, sources, docs = corpus
    with pytest.raises(ValueError, match="required alternative-source search"):
        validate(corpus, analysis_for(sources, docs), searches=[])


def test_typed_tool_payload_uses_json_native_dates(corpus):
    _, sources, docs = corpus
    payload = analysis_for(sources, docs).model_dump()
    assert json.loads(json.dumps(payload))["events"][0]["event_date"] == "2026-12-17"
    payload["events"][0]["event_date"] = "2026-02-30"
    with pytest.raises(ValueError):
        Investigation.model_validate(payload)


def test_company_statement_is_not_regulatory_proof(corpus):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    analysis.events[0].claims[0].status = "documented"
    assert (
        validate(corpus, analysis)["events"][0]["claims"][0]["status"]
        == "issuer_statement"
    )


def test_unknown_event_update_is_rejected(corpus):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    analysis.events[0].updates_event_id = "some-other-company-event"
    with pytest.raises(ValueError, match="unknown event"):
        validate(corpus, analysis)


def test_restart_deduplication_and_event_revisions(corpus):
    store, sources, docs = corpus
    target_id = docs["cancellation"]["id"]
    result = validate(corpus, analysis_for(sources, docs))
    run_id = store.start_run(sources.company, "demo")
    store.save_analysis(run_id, sources.company, "demo", result, [target_id])
    reopened = Store(store.path)
    sources.collect()
    assert len(reopened.documents(sources.company, "demo")) == 7
    event_id = reopened.events(sources.company, "demo")[0]["id"]
    updated = deepcopy(result)
    updated["events"][0]["updates_event_id"] = event_id
    updated["events"][0]["summary"] = "Заказчик предоставил дополнительную информацию."
    reopened.save_analysis(run_id, sources.company, "demo", updated, [target_id])
    assert len(reopened.events(sources.company, "demo")) == 1
    with reopened.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 2
    assert reopened.document(target_id)["processed"] == 1


def test_demo_and_live_are_separate(corpus):
    store, sources, _ = corpus
    assert store.documents(sources.company, "live") == []
    assert store.events("NVIDIA", "live") == []


def test_feed_metadata_is_not_article_evidence():
    items = parse_feed(
        "<rss><channel><item><title>Headline</title><link>https://news.example.com/story</link><pubDate>Fri, 18 Dec 2026 10:00:00 GMT</pubDate><description>Snippet only</description></item></channel></rss>"
    )
    assert len(items) == 1
    assert "text" not in items[0]
    assert items[0]["published"].startswith("2026-12-18")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://example.com",
        "https://user:secret@example.com",
        "https://127.0.0.1",
        "https://[::1]",
    ],
)
def test_private_and_non_https_urls_rejected(url):
    with pytest.raises(SourceError):
        validate_url(url)


def test_status_read_does_not_mark_active_run_interrupted(tmp_path):
    settings = Settings(root=tmp_path)
    app = Application(settings)
    run_id = app.store.start_run("Aster Compute (fictional)", "demo")
    other_reader = Application(settings)
    assert (
        other_reader.store.runs("Aster Compute (fictional)", "demo")[0]["id"] == run_id
    )
    assert (
        other_reader.store.runs("Aster Compute (fictional)", "demo")[0]["state"]
        == "running"
    )


def test_runtime_config_does_not_copy_credentials_or_old_runtime_env(tmp_path):
    from openminion.base.config import OpenMinionConfig
    from openminion.services.brain.metadata import resolve_agent_budgets

    connector = tmp_path / "connector.json"
    connector.write_text(
        json.dumps(
            {
                "providers": {
                    "openai": {"model": "test-model", "api_key": "do-not-copy"}
                },
                "chatgpt": {"enabled": True, "auth_file": "/private/auth.json"},
                "runtime": {"env": {"SECRET": "do-not-copy"}},
            }
        )
    )
    settings = Settings(root=tmp_path / "app", connector_config=connector)
    text = settings.runtime_config().read_text()
    assert "do-not-copy" not in text
    assert "api_key" not in text
    assert json.loads(text)["action_policy"]["mode"] != "bypass"
    config = OpenMinionConfig.from_dict(json.loads(text))
    budgets = resolve_agent_budgets(
        config, override_value=lambda name: config.runtime.env.get(name, "")
    )
    assert budgets.max_total_llm_tokens == 300000
    assert budgets.max_elapsed_ms == 600000
    assert budgets.max_ticks_per_user_turn == 48
    assert budgets.max_tool_calls == 32
    assert budgets.max_a2a_calls == 0


def test_provider_failure_preserves_pending_news_and_never_creates_a_verdict(
    tmp_path, monkeypatch
):
    from openminion import ProviderError

    settings = Settings(root=tmp_path)
    app = Application(settings)
    company = "Aster Compute (fictional)"
    run_id = app.store.start_run(company, "demo")

    def reject_provider(*_):
        raise ProviderError("expired grant", code="AUTH_ERROR")

    monkeypatch.setattr("examples.equity_watch.app.investigate", reject_provider)
    app.lock.acquire()
    app._work("demo", "investigate", run_id, settings)
    run = app.store.runs(company, "demo")[0]
    assert run["state"] == "failed"
    assert run["payload"]["results"] == []
    assert "chatgpt-local.sh login" in run["payload"]["errors"][0]["message"]
    assert app.store.events(company, "demo") == []
    assert all(not d["processed"] for d in app.store.documents(company, "demo"))
    assert not app.lock.locked()


def test_prices_skip_missing_closes_and_use_exchange_dates():
    from examples.equity_watch.market import parse_prices

    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": "NVDA",
                        "currency": "USD",
                        "exchangeTimezoneName": "America/New_York",
                    },
                    "timestamp": [1767227400, 1767313800, 1767400200],
                    "indicators": {"quote": [{"close": [180.5, None, 184.25]}]},
                }
            ]
        }
    }
    result = parse_prices(payload, "NVDA")
    assert result["points"] == [
        {"date": "2025-12-31", "close": 180.5},
        {"date": "2026-01-02", "close": 184.25},
    ]
    payload["chart"]["result"][0]["meta"]["symbol"] = "AAPL"
    with pytest.raises(SourceError, match="different stock"):
        parse_prices(payload, "NVDA")


def test_price_cache_is_scoped_and_rejects_arbitrary_symbols(monkeypatch):
    from examples.equity_watch import market

    calls = []

    def prices(url):
        calls.append(url)
        symbol = "AAPL" if "/AAPL?" in url else "NVDA"
        return json.dumps(
            {
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": symbol,
                                "currency": "USD",
                                "exchangeTimezoneName": "America/New_York",
                            },
                            "timestamp": [1767227400, 1767313800],
                            "indicators": {"quote": [{"close": [100, 101]}]},
                        }
                    ]
                }
            }
        )

    monkeypatch.setattr(market, "fetch", prices)
    history = market.PriceHistory()
    assert history.get("NVDA", "3mo")["symbol"] == "NVDA"
    history.get("NVDA", "3mo")
    assert history.get("AAPL", "3mo")["symbol"] == "AAPL"
    history.get("NVDA", "1y")
    assert len(calls) == 3
    for symbol, period in [("https://internal", "3mo"), ("NVDA", "unbounded")]:
        with pytest.raises(ValueError):
            history.get(symbol, period)
    assert len(calls) == 3


def test_invalid_prices_are_not_drawn():
    from examples.equity_watch.market import parse_prices

    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": "NVDA",
                        "currency": "USD",
                        "exchangeTimezoneName": "America/New_York",
                    },
                    "timestamp": [1767227400, 1767313800],
                    "indicators": {"quote": [{"close": [100, float("nan")]}]},
                }
            ]
        }
    }
    with pytest.raises(SourceError, match="invalid close"):
        parse_prices(payload, "NVDA")
    with pytest.raises(SourceError, match="unavailable"):
        parse_prices(
            {"chart": {"result": None, "error": {"code": "Not Found"}}}, "NVDA"
        )


def test_selected_company_controls_discovery_and_isolates_history(
    tmp_path, monkeypatch
):
    from examples.equity_watch import sources as source_module

    urls = []

    def fetch(url):
        urls.append(url)
        if "submissions" in url:
            return json.dumps(
                {
                    "filings": {
                        "recent": {
                            "form": ["10-K"],
                            "filingDate": ["2026-07-30"],
                            "accessionNumber": ["000-123"],
                            "primaryDocument": ["annual.htm"],
                        }
                    }
                }
            )
        return "<rss><channel><item><title>Microsoft update</title><link>https://example.test/msft</link></item></channel></rss>"

    monkeypatch.setattr(source_module, "fetch", fetch)
    settings = Settings(root=tmp_path)
    app = Application(settings)
    app.store.add_document(
        company="NVIDIA",
        mode="live",
        url="https://example.test/nvda",
        title="NVIDIA only",
    )
    run_id = app.start("live", "collect", symbol="MSFT")
    assert app.lock.acquire(timeout=5)
    app.lock.release()
    microsoft = app.state("live", "MSFT")
    nvidia = app.state("live", "NVDA")
    assert microsoft["company"] == "Microsoft"
    assert len(microsoft["documents"]) == 2
    assert microsoft["runs"][0]["state"] == "collected"
    assert microsoft["runs"][0]["id"] == run_id
    assert app.settings.symbol == "NVDA"
    assert not nvidia["runs"]
    assert [doc["title"] for doc in nvidia["documents"]] == ["NVIDIA only"]
    assert any("CIK0000789019.json" in url for url in urls)
    assert not any("nvidianews" in url for url in urls)
    with pytest.raises(ValueError, match="Unsupported stock"):
        app.start("live", symbol="UNKNOWN")
    assert not app.lock.locked()


@pytest.mark.parametrize(
    ("materiality", "novelty", "eligible"),
    [
        ("high", "new", True),
        ("medium", "update", True),
        ("low", "new", False),
        ("unclear", "new", False),
        ("high", "recap", False),
        ("high", "unclear", False),
    ],
)
def test_chart_requires_material_new_information(
    corpus, materiality, novelty, eligible
):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    relevance = analysis.events[0].price_relevance
    relevance.materiality = materiality
    relevance.novelty = novelty
    assert validate(corpus, analysis)["events"][0]["chart_eligible"] is eligible


def test_materiality_needs_supported_claims_and_valid_references(corpus):
    _, sources, docs = corpus
    analysis = analysis_for(sources, docs)
    analysis.events[0].price_relevance.claim_indexes = [8]
    with pytest.raises(ValueError, match="unknown claim"):
        validate(corpus, analysis)
    analysis.events[0].price_relevance.claim_indexes = []
    assert not validate(corpus, analysis)["events"][0]["chart_eligible"]
    analysis.events[0].price_relevance.claim_indexes = [0]
    analysis.events[0].claims[0].evidence[1].relation = "context"
    result = validate(corpus, analysis)["events"][0]
    assert result["claims"][0]["status"] == "unverified"
    assert not result["chart_eligible"]


def test_legacy_reports_are_preserved_but_not_price_screened(corpus):
    store, sources, docs = corpus
    result = validate(corpus, analysis_for(sources, docs))
    event = result["events"][0]
    event.pop("price_relevance")
    event.pop("chart_eligible")
    run_id = store.start_run(sources.company, sources.mode)
    store.save_analysis(
        run_id, sources.company, sources.mode, result, [docs["cancellation"]["id"]]
    )
    app = Application(Settings(root=store.path.parent))
    legacy = app.state("demo")
    assert len(legacy["events"]) == 1
    assert legacy["chart_events"] == []
    result = validate(corpus, analysis_for(sources, docs))
    store.save_analysis(
        run_id, sources.company, sources.mode, result, [docs["cancellation"]["id"]]
    )
    assert len(app.state("demo")["chart_events"]) == 1


def daily_report(corpus):
    from examples.equity_watch.models import DailyBrief

    _, sources, docs = corpus
    event = analysis_for(sources, docs).events[0]
    return DailyBrief(
        company=sources.company,
        day="2026-12-17",
        summary="Delivery scheduling is documented, but the cancellation allegation remains disputed.",
        fact_consensus="aligned",
        impact_consensus="aligned",
        confidence="high",
        agreements=[
            {
                "text": "The company announced a delayed delivery schedule.",
                "references": [{"event_index": 0, "claim_index": 0}],
            }
        ],
        disagreements=[],
        historical_context=[],
        developments=[event],
        short_term="The delay may shift recognition of revenue into a later quarter.",
        long_term="Longer-term consequences depend on whether orders remain active.",
        limitations=["The corpus is synthetic and coverage is partial."],
    )


def validate_daily(corpus, report, reads=None):
    from examples.equity_watch.investigate import validate_daily_brief

    store, sources, docs = corpus
    return validate_daily_brief(
        report,
        store,
        reads if reads is not None else {doc["id"] for doc in docs.values()},
        [{"query": "alternatives"}],
        sources.company,
        sources.mode,
        "2026-12-17",
        set(),
    )


def test_daily_consensus_does_not_count_copies_as_votes(corpus):
    report = daily_report(corpus)
    result = validate_daily(corpus, report)
    assert result["fact_consensus"] == "insufficient"
    assert result["impact_consensus"] == "insufficient"
    assert result["confidence"] == "low"
    assert result["chart_eligible"]
    assert result["coverage"]["read_for_day"] == 2
    _, _, docs = corpus
    report.developments[0].claims[0].evidence.append(
        Evidence(
            document_id=docs["aster-update"]["id"],
            quote="The company lowered its annual revenue outlook from $120 million to $105 million.",
            relation="supports",
            origin="claimed independent outlet",
            origin_basis="Article repeats the issuer statement.",
        )
    )
    assert validate_daily(corpus, report)["fact_consensus"] == "insufficient"


def test_daily_consensus_preserves_independent_support(corpus):
    report = daily_report(corpus)
    _, _, docs = corpus
    report.developments[0].claims[0].evidence.append(
        Evidence(
            document_id=docs["delivery-confirmation"]["id"],
            quote="We received a revised February 2027 delivery schedule from Aster Compute for our equipment order.",
            relation="supports",
            origin="customer",
            origin_basis="The customer's own statement about its order.",
        )
    )
    result = validate_daily(corpus, report)
    assert result["fact_consensus"] == "aligned"
    assert result["confidence"] == "high"


def test_daily_brief_rejects_wrong_dates_unknown_references_and_unread_evidence(corpus):
    report = daily_report(corpus)
    report.day = "2026-12-16"
    with pytest.raises(ValueError, match="date"):
        validate_daily(corpus, report)
    report.day = "2026-12-17"
    report.agreements[0].references[0].event_index = 3
    with pytest.raises(ValueError, match="unknown event or claim"):
        validate_daily(corpus, report)
    report.agreements[0].references[0].event_index = 0
    with pytest.raises(ValueError, match="selected day"):
        validate_daily(corpus, report, reads=set())
    report.developments[0].claims[0].evidence[
        0
    ].quote = "This quote does not exist in the source."
    with pytest.raises(ValueError, match="Quote not found"):
        validate_daily(corpus, report)


def test_daily_brief_storage_is_scoped_by_company_day_and_mode(corpus):
    store, sources, _ = corpus
    brief = validate_daily(corpus, daily_report(corpus))
    run_id = store.start_run(sources.company, "demo")
    store.save_daily_brief(run_id, sources.company, "demo", brief)
    replacement = deepcopy(brief)
    replacement["summary"] = (
        "Updated daily synthesis retaining the same source-grounding contracts."
    )
    store.save_daily_brief(run_id, sources.company, "demo", replacement)
    reopened = Store(store.path)
    assert len(reopened.daily_briefs(sources.company, "demo")) == 1
    assert (
        reopened.daily_briefs(sources.company, "demo")[0]["summary"]
        == replacement["summary"]
    )
    assert reopened.daily_briefs(sources.company, "live") == []
    assert reopened.daily_briefs("Microsoft", "demo") == []
    app = Application(Settings(root=store.path.parent))
    assert len(app.state("demo")["daily_briefs"]) == 1
    with pytest.raises(ValueError):
        app.start("demo", "daily", day="not-a-day")
    assert not app.lock.locked()


def test_daily_context_requires_earlier_cited_evidence_and_excludes_future(corpus):
    store, sources, docs = corpus
    report = daily_report(corpus)
    from examples.equity_watch.models import ConsensusPoint

    report.historical_context = [
        ConsensusPoint.model_validate(
            {
                "text": "The earlier outlook maintained a December shipment schedule.",
                "references": [{"event_index": 0, "claim_index": 0}],
            }
        )
    ]
    with pytest.raises(ValueError, match="earlier source"):
        validate_daily(corpus, report)
    report.developments[0].claims[0].evidence.append(
        Evidence(
            document_id=docs["november-results"]["id"],
            quote="The company maintained its annual revenue outlook.",
            relation="context",
            origin="issuer",
            origin_basis="The earlier company results statement.",
        )
    )
    assert validate_daily(corpus, report)["historical_context"]
    future = store.add_document(
        company=sources.company,
        mode=sources.mode,
        url="https://example.test/future",
        title="Future update",
        published="2026-12-18",
    )
    with pytest.raises(ValueError, match="after the selected day"):
        validate_daily(corpus, report, reads={future, docs["cancellation"]["id"]})


def test_failed_daily_generation_preserves_previous_brief(corpus, monkeypatch):
    from examples.equity_watch import app as app_module

    store, sources, _ = corpus
    brief = validate_daily(corpus, daily_report(corpus))
    original = store.start_run(sources.company, "demo")
    store.save_daily_brief(original, sources.company, "demo", brief)
    app = Application(Settings(root=store.path.parent))

    def fail(*args, **kwargs):
        raise ValueError("Daily model failure")

    monkeypatch.setattr(app_module, "investigate", fail)
    run_id = app.start("demo", "daily", day="2026-12-17")
    assert app.lock.acquire(timeout=5)
    app.lock.release()
    assert store.runs(sources.company, "demo")[0]["id"] == run_id
    assert store.runs(sources.company, "demo")[0]["state"] == "failed"
    assert store.daily_briefs(sources.company, "demo")[0]["run_id"] == original
