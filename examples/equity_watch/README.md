# Equity Watch

A local company-news research workspace built on OpenMinion **0.1.27**.
One agent reads a day's publications, searches for alternative sources, inspects
dated company context and returns a structured daily consensus. The application checks
that every quoted passage exists in a document actually read during that run.

## Run in this checkout

The existing `.venv` and local ChatGPT subscription connector are used. No new
environment or API key is required. The connector is a local extension ported
onto the official `v0.1.27` release; it is not part of that upstream release.
For a fresh checkout, follow the repository's [installation guide](../../docs/getting-started.md#fast-bootstrap-contributors),
then run `./scripts/chatgpt-local.sh setup` to configure your own subscription.
OAuth credentials and generated application state stay local and ignored by Git.

```bash
# Run from the repository root.
./scripts/chatgpt-local.sh login    # if the saved grant expired / invalid_grant
.venv/bin/python -m examples.equity_watch serve
```

Open <http://127.0.0.1:8327>. Live sources opens by default. Select a stock,
collect sources, select a publication date and click **Generate daily brief**.
Individual publication investigations remain available. The interface and new reports
use English; existing reports and original source quotations keep their language.
The server listens on loopback only. `--port` changes its port.

```bash
.venv/bin/python -m examples.equity_watch collect --mode live
.venv/bin/python -m examples.equity_watch collect --mode live --symbol AAPL
.venv/bin/python -m examples.equity_watch run --mode demo
.venv/bin/python -m examples.equity_watch daily --mode live --symbol NVDA --day 2026-12-18
.venv/bin/python -m examples.equity_watch status --mode live
```

The server owns a process lock. Stop it before invoking `run`, `daily` or `collect`
against the same data root, or pass a separate `--root /absolute/path`.
`status` is read-only with respect to existing runs. `--connector-config`
selects an existing subscription configuration; credentials are never copied.

## Scope

- **Live:** NVIDIA, Apple, Microsoft, Amazon and Tesla. Discovery uses each
  company's SEC EDGAR filings and Bing News RSS, plus NVIDIA's newsroom RSS.
  Documents, events and runs are scoped to the selected company.
  The window is 90 days, with older annual filings
  available for baseline context. Feed/search limits mean partial coverage;
  the interface shows actual source dates and collection errors.
- **Price chart:** daily Yahoo Finance closes for one, three or six months or
  one year. The unofficial endpoint may become unavailable or rate-limited;
  failures are visible, and prices are never replaced with synthetic data.
  A five-minute in-memory cache bounds repeated fetches. The source, currency,
  market time zone and retrieval timestamp are shown. The latest bar may be
  incomplete; this is not a real-time trading feed. Prices are not agent evidence.
- **Materiality screening:** every new report assesses financial materiality,
  novelty and a concrete mechanism linked to its evidence-backed claims.
  The model must explain the scale relative to the company. Routine publicity,
  minor product features, stock-picking opinions and recaps do not qualify
  without specific evidence of material new business information.
- **Daily consensus:** one saved brief per company, mode and publication date,
  with a combined conclusion, separate factual/impact consensus, confidence,
  agreed facts, disagreements, dated history and short/long-term hypotheses.
  Each factual point references specific claims and their checked quotations.
  The agent reads available day publications plus older context and searches
  alternative confirmation and contradictions. Prior daily summaries are context,
  not independent evidence. Sparse support produces an insufficient consensus.
  Regeneration replaces the selected day's current brief; prior run results
  retain earlier outputs. Failed regeneration preserves the previous brief.
- **Markers:** daily briefs with at least one assessed new/updated development
  of medium/high materiality and supporting claims qualify. Raw headlines and
  individual investigations do not create chart markers. Saved dates open the
  full daily consensus; individual reports and the source archive stay available.
  Markers are grouped by market session. Non-trading dates map to the next
  available session; briefs outside
  the displayed price interval are omitted. Relevance is a model assessment,
  not proof of an actual price effect, its direction or independent corroboration.
- **Demo:** seven explicitly synthetic documents about fictional Aster Compute,
  dated October–December 2026. They contain a delayed product launch, an outlook
  revision, a press-release copy, a customer statement and a conflicting rumor.
  Search uses this fixed local corpus. Analysis still requires a real model
  through OpenMinion; there are no prewritten model verdicts.
- One manual investigation per click, at most six alternative-source searches
  and twelve distinct source reads. Repeated source URLs are deduplicated.
- Days/weeks and months/quarters are explanatory hypotheses, not price targets
  or trade recommendations. Company statements are distinguished from filings.

## OpenMinion integration

`investigate.py` constructs `APIRuntime` with explicit application roots and an
`Agent` exposing only five `@tool(min_scope="READ_ONLY", idempotent=True)` tools:

1. `get_pending_news`: target publication or selected-day index (forced first tool).
2. `get_company_context`: dated archive index, previous event IDs and earlier daily summaries.
3. `search_sources`: bounded alternative-source discovery.
4. `read_source`: full text snapshot for evidence.
5. `submit_analysis` or `submit_daily_brief`: the mode's typed proposal, validated
   in memory without publishing or persisting it; the host owns the database write.

`submit_analysis(report: Investigation)` exposes the nested Pydantic schema
through the SDK's tool contract; daily mode uses `submit_daily_brief(report: DailyBrief)`.
Daily references are checked against validated developments/claims. Known shared
origins are grouped before allowing aligned/high-confidence agreed facts; missing
independent support downgrades the common conclusion instead of counting copies.
Historical points require an earlier quoted source tagged as context. Daily mode
filters out later publication dates in discovery, history and source reads.
Publication-date filtering is not a point-in-time archive: fetched pages may have
later edits. Historical coverage is partial, not a historical-market backtest.
Successful reply text alone is not accepted:
the host requires an accepted typed tool submission, a recorded search, a read target, a context-tool
call, valid previous-event IDs and exact quotations from read documents.
Unsupported confirmation statuses are conservatively downgraded or rejected.
Different domains alone do not prove independent reporting: origin grouping is
an explicit agent assessment, with explanations visible beside each citation.
The SDK's final conversational reply is displayed separately. Live probes have
returned freshness or token-budget refusals after a typed report was accepted.
The UI preserves this distinction rather than
claiming runtime approval of the proposed analysis.

The agent cannot write files, run a shell or publish externally. An approval
callback denies unexpected write requests; normal read-only tools run under the
SDK action policy. The host persists validated proposals. Automatic SDK memory
extraction is disabled because the application owns its source/event archive.
Each investigation uses a fresh session, with prior context supplied explicitly.
The application sets a 600-second turn limit, 32 SDK tool calls, 48 ticks and
a 300,000 total-token budget, in addition to its source-read/search
limits. ISO dates stay strings so nested tool arguments remain JSON-native.
The SDK service resolves budget overrides from explicit `runtime.env` keys;
the top-level `brain.budgets` block is not used by this launch path in 0.1.27.
The runtime is closed in `finally` via `contextlib.closing`; the public
`APIRuntime` in 0.1.27 does not implement a context manager.

## Persistence and diagnostics

All generated state is ignored by Git under `.openminion/equity-watch/`:

- `news.sqlite`: source snapshots, events/revisions, daily briefs and run results;
- `agents.json`: app configuration referencing the existing credential store;
- `runtime/`, `runtime-home/`: isolated SDK runtime state;
- `evidence/<run-id>.json`: executed tool calls and results, including failed runs.

Runs record the SDK version, session/thread/run IDs, returned SDK statistics,
elapsed time and actual tool invocations. Source snapshots are immutable after
the first successful read. A correction published at a new URL is discoverable;
automatic versioning of edits at the same URL is outside v0.1.

Model, extraction, validation and network failures remain failures. No synthetic
analysis is silently substituted. An interrupted run remains unprocessed and
is marked interrupted at the next exclusive application startup.

## Validation

```bash
.venv/bin/python -m pytest -q tests/examples/test_equity_watch.py
.venv/bin/python -m pytest -q tests/llm/test_chatgpt_plan.py
.venv/bin/python -m ruff check .
```

Tests cover fabricated citations, unread evidence, mandatory alternative search,
press-release duplication, company-statement classification, unknown event
updates, persistence/revisions, corpus isolation, selected-company discovery,
price identity/validity, exchange dates, bounded caching and private URL rejection.
Materiality controls cover qualifying new information, recaps, low/unclear
relevance, unsupported and invalid claim references, and legacy-report exclusion.
Daily controls cover independent support versus copies, invalid references,
dated historical evidence, future-source exclusion, scoped persistence and failed
regeneration preserving the last accepted brief.
Connector tests exercise the actual SDK against a controlled transport, not a
live subscription. A real provider-backed run is separate acceptance evidence.

For the hackathon, record a 1–5 minute real-model demo and include the source
repository, setup instructions, building blocks tested and product feedback.
See `BUILD_NOTES.md` for the current acceptance record and known limitations.
