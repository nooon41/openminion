# Building blocks tested and implementation review

Base: official `v0.1.27`, commit `0bdf9fc`, checked out on 2026-12-18 on
`codex/equity-watch`. Previous local work remains in the named Git stash
`pre-0.1.27 local changes and ChatGPT connector 2026-12-18`; a second copy is
outside the repository at `/private/tmp/openminion-upgrade-20261218`.

## SDK components

| Component | Implementation / evidence |
| --- | --- |
| Model/provider | Existing local ChatGPT subscription OAuth/Responses connector ported to 0.1.27; 29 controlled-transport tests pass. |
| Agent and tools | Public `Agent`, five scoped tools and forced entry tool; actual calls are recorded by the tool implementations. |
| Typed output | Nested Pydantic `Investigation` or `DailyBrief` argument on the exposed submission tool, followed by host evidence validation. |
| Permissions | Read-only tool declarations, explicit exposure list, normal action policy and deny callback for unexpected effects. |
| Sessions | Fresh per investigation; identifiers retained in run evidence. No claim of implicit cross-session recall. |
| Context/history | App-owned SQLite source archive and event revisions supplied through a tool. Native automatic memory extraction is intentionally off. |
| Diagnostics | Version, SDK result IDs/stats, duration, tool receipts, source failures and validation failures. |

## Latest daily-consensus acceptance

Recording follow-up against `3d8f0ddf`: the daily panel previously replaced its
body on every polling refresh, collapsing evidence details. `daily.js` now uses
a content key, matching the existing event-list pattern; a company/date/report
change still rebuilds the body, while busy state and SDK status continue updating.
Reviewed the complete three-line source delta and source-view navigation during
recording. Quote validation, permissions and persistence are unchanged. The 35
application tests, Ruff, JavaScript syntax, required `make lint` and diff checks
passed again. The recording run `35d9ef4ec58344a999c748dce2e42cd5` reached the
provider quota and preserved the earlier brief. The local edited demo explicitly
labels that failure and the earlier real-model result as separate runs.

Reviewed base `0bdf9fc8768e578a6b8394cae791bd13e4bdc7f9` plus the uncommitted
`codex/equity-watch` working tree. Reviewed the complete daily delta in
`models.py`, `investigate.py`, `app.py`, `store.py`, the CLI/HTTP owner, static
HTML/CSS and all three scripts, focused tests and documentation. Existing
Python snake_case/PascalCase and UI camelCase conventions are preserved.

- A single public SDK Agent exposes five read-only tools; daily mode substitutes
  the typed `submit_daily_brief` tool. The small shared acceptance helper serves
  the two concrete typed contracts. No core orchestration or permission changes.
- Source reads, quote checks, source-origin grouping, claim references and
  earlier-context evidence remain enforced. Daily mode excludes later reported
  publication dates. Prior daily summaries provide context, not independent votes.
- SQLite retains one current brief per company/mode/day. Earlier successful run
  payloads retain previous outputs; failed regeneration leaves the saved brief
  unchanged. The existing company/mode isolation and startup lock remain intact.
- Live NVIDIA run `bdc033e73f514bfe8c366ccb19b11220` completed in 202.78 seconds.
  It read five of 17 archived day publications and two other documents, used six
  searches and supplied one earlier-source context point. It retained insufficient
  factual/impact consensus with low confidence and no material chart marker.
  The final SDK reply reached its token budget after accepting the typed report;
  it is displayed separately. This is not SDK approval of financial conclusions.
- Real-model synthetic run `f9ab86b153514d1498ab3a0bb03de34b` consolidated the
  shipment delay and guidance cut, recognized the shared issuer source chain and
  retained low confidence rather than manufacturing independent confirmation.
  Receipt: `/private/tmp/equity-watch-daily-acceptance.log`.
- Chrome verified generation through the date control, saved-date navigation,
  distinct factual/impact consensus, coverage, quote expansion and source viewing.
  The live probe preceded the final prior-brief-index refinement; after that
  change the server was restarted and the saved report was inspected again.
- Final validation: **35 application tests passed** with no warnings;
  full-repository Ruff, affected Python format checks, syntax checks for all
  three JavaScript files, `git diff --check` and required `make lint` passed.
  Lint used `OPENMINION_EVAL_ROOT=/private/tmp/equity-watch-openminion-eval`;
  output: `/private/tmp/equity-watch-daily-final-lint.log`.
- Credential-pattern scanning found no obvious secrets in the added application
  or connector files. OAuth state, app data and `.venv` are ignored. At this
  review point, no files had been pushed to GitHub. No claim of production
  readiness or full news coverage.

Outstanding limits: partial discovery and article extraction, model-assessed
source independence/materiality, conservative insufficient-consensus outcomes,
and SDK final-reply budget/freshness refusals. Publication-date filtering is not
a historical point-in-time archive. No new environment or dependency was added
for daily consensus, and no checks or guards were relaxed.

## Earlier acceptance record

- 17 application tests passed, including source-grounding failure cases,
  deduplication, persistence, revision history and private-address rejection.
- 29 connector tests passed on 0.1.27, including actual `Agent.run` through a
  controlled subscription transport. Loopback OAuth was run outside sandbox.
- Full-repository Ruff check passed.
- Combined application, connector, SDK tool-risk and session tests: 80 passed.
- Required `make lint` passed with
  `OPENMINION_EVAL_ROOT=/private/tmp/equity-watch-openminion-eval` pointing to
  the official evaluation checkout. The first attempt correctly failed on that
  missing external prerequisite; no gate was disabled or baseline raised.
- Live source collection returned 26 documents from NVIDIA and SEC. A more
  specific news query returned zero results; discovery was narrowed to the
  company name instead of silently treating an empty query as broad coverage.
- Browser inspection verified mode switching, the source library, a historical
  document viewer and visible failure reporting.
- The expired subscription grant was renewed successfully. A first live model
  investigation executed two searches and five source reads, including older
  context, but the SDK returned an operation-budget refusal rather than the
  requested typed final reply. The run failed output validation and created no
  event. Its receipts remain in `/private/tmp/equity-watch-acceptance/evidence/`.
- The typed path exposed a second concrete failure: a nested Python `date`
  reached SDK argument serialization and failed before the tool executed
  (`Object of type date is not JSON serializable`). The application now uses
  ISO date strings with a calendar validator. A regression test verifies native
  JSON serialization; no SDK-core changes were needed.
- A real model-backed typed report completed in **67.83 seconds**, with 9 SDK
  LLM calls, 9 executed tools, 5 document reads and 1 alternative-source search.
  All cited quotes passed host validation. The report distinguished a disputed
  cancellation rumor, a corroborated delivery delay and an issuer-only revenue
  outlook. Receipt: `/private/tmp/equity-watch-acceptance-native.log`.
- The complete browser workflow also completed in **70.84 seconds**, with 8
  executed tools, 4 document reads and 1 search. Its report and sources are
  persisted in the default application root and were inspected in Chrome,
  including opening a citation's source document. Run:
  `335ebe82919142c48e05ff09a2218e65`.
- A live NVIDIA-source investigation also completed in **112.47 seconds**,
  with 13 SDK LLM calls, 10 tool calls and no tool errors. It reviewed a Huawei
  competitor-news item, searched alternatives and conservatively retained
  single-source-chain statuses rather than inventing independent confirmation.
  The report explicitly disclosed text truncation and limited verification.
  Run: `f663630053c94363b761bfc5a31a6de6`.
  Its four reads covered current news and a one-week-old item; it explicitly
  did not establish a verified multi-month baseline. The 90-day archive is
  available, but coverage and selection remain limited in v0.1. The final SDK
  reply hit its decision-context token budget after typed submission; this
  raw reply is visible separately in the interface.
- **Final-reply limitation:** after accepting the structured report, the SDK's
  freshness guard replaced the conversational reply with a current-finance
  grounding refusal. SDK run_state was completed. The application displays the
  raw final reply separately and does not claim SDK approval of the analysis.
  The accepted report and its evidence, not that final text, are the application
  result. This behavior is recorded as product feedback, not hidden or patched.

## Findings and feedback

- Materiality revision on base `0bdf9fc` plus the prior uncommitted UI:
  reviewed `models.py`, investigation validation/prompt/tool descriptions,
  application state, chart and research UI/CSS, focused tests and docs.
  `PriceRelevance` follows the existing typed model owner; materiality, novelty,
  financial mechanism and zero-based claim references are explicit model output.
  Host validation checks references after evidence-status normalization and
  derives `chart_eligible`; the model cannot submit that derived field.
  Financial significance remains a model judgment, not a keyword rule or
  a claim of causal market impact. No SDK-core or permission changes.
- Only medium/high new or updated events with supported referenced claims
  reach `chart_events`, chart markers or the default material-news view.
  Unassessed legacy reports are preserved but excluded. Full reports and raw
  source archives remain accessible. Removed raw-document marker routing and
  its unused styling; corrected stale tool descriptions claiming two searches
  and five reads despite the configured six/twelve limits.
- Validation: 29 application tests passed; full-repository Ruff, required
  `make lint`, both JavaScript syntax checks and `git diff --check` passed.
  Node chart controls verified that raw headlines and legacy events produce
  no markers, a qualifying weekend event maps to the next session, and company
  isolation is retained. Chrome showed zero qualifying markers for the three
  legacy NVIDIA reports while All researched events still exposed all three.
- Real-model fixture probe `c4918265ef594c018576e2ff9c59c3d9` completed with
  nine LLM calls, eleven tools and no tool errors (68,945 ms SDK duration).
  Its evidence-validated English report classified the disputed cancellation
  claim as unclear and excluded it from the chart: order value and cancellation
  evidence were absent, while the $15m/12.5% prior guidance cut was already known
  and could not count again as new information. This is synthetic-corpus model
  acceptance, not a live-company materiality or actual-price-effect validation.
  The separate final SDK freshness refusal remains visible. Receipt and output:
  `/private/tmp/equity-watch-materiality-acceptance/` and
  `/private/tmp/equity-watch-materiality-acceptance.log`.

- English UI and price-chart revision, reviewed against base `0bdf9fc` plus
  the preceding uncommitted MVP: checked every delta in app configuration,
  `Application.start/state/_work`, CLI/HTTP routes, source discovery, validation
  messages, the static UI, new `market.py`, focused tests and these docs.
  Identifiers follow the existing Settings/Application/LiveSources vocabulary
  and the UI's camelCase function convention. No SDK-core changes were needed.
- `Settings.symbol` freezes each background run's company; existing SQLite
  company/mode keys scope its sources, events and runs without a migration.
  The real start-to-worker test selects Microsoft while the application default
  remains NVIDIA, and verifies that NVIDIA's documents and runs stay separate.
  The supported five-symbol catalog was checked against live SEC submissions.
- `market.py` owns the fixed-host price fetch, price-identity and finite-value
  checks, market-session dates and a locked five-minute cache. Its 20 possible
  stock/period keys bound cache size. The chart is separate from agent evidence;
  source/event markers link to existing evidence views without causal claims.
  Unavailable prices remain visible failures. Existing read-only permissions,
  Host/Origin/CSRF checks, citation validation and runtime cleanup are preserved.
- Validation: 21 application tests passed, full-repository Ruff and required
  `make lint` passed, and both JavaScript files passed `node --check`.
  Local HTTP checks returned 200 for the chart script and Microsoft prices,
  400 for unsupported stocks, and 403 for invalid Host and missing CSRF/Origin.
  Chrome checks verified NVIDIA and Apple price history, the one-year period,
  separate Apple collection, marker expansion and keyboard activation. Source
  and event labels were visually inspected. Prior reports retain their original
  language; new reports are requested in English.
- The English Apple live-model probe `44c4db1b40264e188d855aa829672bbd`
  failed without publishing an event: each of three typed proposals was rejected
  because the target publication had not been successfully read. The SDK then
  returned its separate adaptive-loop limit (`24/24 iterations`), despite the
  48-tick brain budget. This does not qualify English-report acceptance; it is
  preserved in the run log and evidence receipt. Price history and archived-source
  markers do not depend on successful model analysis. No guard was relaxed.

- Budget revision on base `0bdf9fc` (uncommitted working tree): reviewed
  `config.py`, the investigation prompt, README, this record and the existing
  configuration regression test. Requested limits are now 300,000 total tokens,
  600 seconds, 48 ticks, 32 tool calls, six searches and twelve document reads.
  The prompt reads its source limits from `Settings`; no core guard changes.
- The first budget rerun (`48ebb9dcb07e494f97370050c738615e`, 87.24 seconds)
  still returned the decision-context budget refusal. Tracing the SDK service
  showed that this launch path ignores top-level `brain.budgets`. The app now
  emits explicit `runtime.env` budget overrides instead. An actual config-loader
  and `resolve_agent_budgets` control resolves 300,000 tokens, 48 ticks, 32 tool
  calls, zero A2A calls and 600,000 ms; removing those overrides restores
  100,000 tokens, 100 ticks, 160 tool calls and two A2A calls. This also corrects
  the earlier documentation's unsupported effective tool/tick limit claims.
  The existing test now covers this boundary as well as rejecting copied secrets
  and old runtime environment settings. Read-only policy, quote validation,
  persistence, timeout cleanup and source-boundary behavior are unchanged.
- The corrected live rerun `922dfaef9bab43379091e77546f631e2` completed in
  66.56 seconds with ten LLM calls, nine tools, four reads, two searches and no
  tool errors. The typed report passed validation. The decision-context budget
  refusal did not recur; the final conversational answer instead hit the
  separate current-finance freshness guard. This revision fixes budget delivery,
  not that distinct grounding limitation. Source selection was model-owned and
  differed between runs; these are not a controlled performance comparison.
  Evidence: `/private/tmp/equity-watch-budget-live-effective.log` and the saved
  run receipt. Final focused tests: 17 passed; full-repository Ruff, required
  `make lint` with the evaluation checkout and `git diff --check` passed.

- SDK and installation metadata initially disagreed (source 0.1.15, installed
  metadata 0.1.14). Updating the checkout and editable metadata resolved this.
  This is a local environment issue, not an upstream SDK bug.
- `APIRuntime` 0.1.27 has `close()` but is not a context manager. Using
  `contextlib.closing` preserves cleanup; the failed initial probe is not a
  provider-execution result.
- Exact quote and tool-receipt validation are necessary: a well-formed typed
  answer alone does not prove the model read evidence or searched alternatives.
- Dedicated source-independence metadata would help research apps. Domain
  counts cannot establish independence; the agent's origin judgments remain
  inspectable hypotheses, with fixture controls for known syndication.

## Deliberate limits

Partial 90-day discovery, five supported live companies, one manual investigation at a time,
no paywall bypass, no guarantee of full article extraction, no claim of causal
price attribution, no historical market backtest. Synthetic fixtures exercise
the present-day research workflow; they are not historical predictive evidence.
The text extractor may include site navigation. It caps stored readable text;
large filings can be incomplete. Related-event matching is model-owned and may
require human review. Source availability and RSS search results can vary.

## Review scope

Reviewed the application source, static UI, tests and the connector-port diff
against the release base. Public SDK calls follow the local SDK examples;
source permission and read-only tools follow the API contracts. Persistence is
host-owned and transactional, with explicit revisions; source/model text is
escaped in the UI. Redirect destinations and public addresses are checked;
this HTTP check is not a network sandbox against DNS rebinding. No brain/core
decision changes from the old checkout were reapplied. No upstream issue or
pull request has been published by this work.
