# Phase 2A: Opportunity Scout department

The first autonomous department and the parallel-execution spine every later department reuses.
It turns the existing browse, search, scrape, and memory foundation into a real team that hunts
and ranks money and value opportunities, then hands back a summarized, sourced report.

## What it does

A single department orchestrator (`graph/discovery.py`, `DiscoveryRunner`) runs five
specialized workers, each on a model suited to its task (`graph/agents.py`,
`build_discovery_workers`):

- `scout_worker` (default model): turns a topic into concrete angles and search directions.
- `scrape_worker` (default model): summarizes the useful signal from each web result.
- `triage_worker` (reason model): scores each opportunity on value, effort, cost, legality, risk.
- `verify_worker` (reason model): notes which opportunities look credible versus unproven.
- `report_worker` (reason model): writes a concise ranked report with next actions and sources.

Leads are grounded in real public-web results from the existing auto-tier `web_search`
executor (SearXNG). The per-lead summarize and triage work fans out across a bounded thread
pool (`graph/pool.py`, `run_parallel`, cap `DISCOVERY_MAX_PARALLEL`, default 4) and converges
before the report. If search is unavailable, the scan still completes from the scout's own
analysis instead of failing.

Workers never talk to each other. The runner is the only orchestrator, so the worker-to-worker
policy block is preserved. Each worker return is audited as a `worker_return` record.

## Tier and safety

`opportunity_scan` is tier `auto`: it only composes already-`auto` public reads and searches
and produces text. It performs no external writes. The topic is checked with `query_is_safe`
(the same secret-bearing-query guard as `web_search`) at both proposal and execution. Results
are bounded (`DISCOVERY_REPORT_MAX_CHARS`, `DISCOVERY_LEAD_SNIPPET_MAX_CHARS`) and redacted
through the existing action-ledger redaction path before persistence.

Real money, posting, account creation, and messages to real people are out of scope here and
stay `step_up` (Slices 2D and 2F).

## Surfaces

- `POST /v1/opportunities/scan` -> `{topic, max_leads, department, source}` returns a ranked
  report, structured `candidates` (score, time_to_test, cost, legality, risk, evidence,
  source_urls, next_actions), leads, sources, and per-worker stages. Candidates come from the
  reasoning model in JSON mode, with a deterministic keyword-based fallback when the model is
  stubbed or returns unparseable output, so a scan always yields ranked, actionable candidates.
- `GET /v1/work-items` returns recent ledger actions for the live work view.
- Control Room: the Opportunity Scout panel (chat-first front page) launches scans, lists
  ranked reports, expands the full report, shows leads and sources, and lets you ask a
  follow-up that routes back through `/v1/org/request`. Motion runs only while a scan is active.

## Uncensored model routing

`agentorg-uncensored` (dolphin3:8b) was defined but never routed to. `model_routing.py` now
routes legal adult and creative gray-area requests to it to reduce false refusals, and never
routes universally illegal content (sexual content involving minors) to it. This is fewer
needless refusals on lawful content, not a removal of legal boundaries.

## Tests

- `tests/test_opportunity_policy.py`: a decision per proposal and execution path (safe and
  secret-bearing topics).
- `tests/test_opportunity_flow.py`: end-to-end scan with ranked leads and sources, graceful
  degradation when search is unavailable, secret-topic block, dry-run, and the work-items view.
- `tests/test_parallel_pool.py`: order preservation and bounded concurrency.
- `tests/test_uncensored_routing.py`: adult and creative route to uncensored, normal and code
  requests are unaffected, hard-blocked content never routes to uncensored.

## Verified

- 159 backend tests pass offline in stub mode.
- Live scan through the Docker stack returned real SearXNG leads with real source URLs across
  all five stages.
- Control Room production build passes; browser QA ran a scan that returned three ranked leads
  with no console errors.

## Next

Slice 2B: a Daily-life assistant department that reuses this exact pattern. See
`docs/master-plan.md`.
