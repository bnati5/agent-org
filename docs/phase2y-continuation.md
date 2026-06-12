# Slice 2Y Continuation Contract: Audit Ledger and Remaining Work

This is the durable handoff for the grounded deep research department. It exists so that any
agent or model can continue this work cold, without this conversation. Read
`docs/phase2y-grounded-deep-research.md` first for the architecture and design rationale; this
file is the work ledger: what the adversarial audit found, how each confirmed finding was fixed
and which test locks it, and exactly how to implement everything that remains, in priority
order, with acceptance criteria.

Branch: `feat/grounded-deep-research`. Commits so far: `f7f3efe` (Phases 1-4), `de20ac7`
(Tier-1 SOTA hardening), `b018578` (audit hardening + Telegram Phase 5).

## 0. How to verify the current state before touching anything

```
uv run --directory services/org-control --extra dev pytest          # expect 302+ passing
uv run --directory services/org-control --extra dev pytest tests/test_research_audit_fixes.py
```

Offline tests need no Docker, no Ollama, no network. `ORG_CONTROL_MODEL_MODE=stub` is the
default. The full stack smoke needs Docker (`scripts/verify.ps1`) and Ollama with `qwen3:8b`
pulled (see `docs/model-strategy.md`).

## 1. Non-negotiable invariants (do not regress these, ever)

Every change must keep these true. They are the product. Each is enforced in code and has
tests; if a change makes one inconvenient, the change is wrong, not the invariant.

1. No result reaches any surface unless its `primary_url` was actually fetched this run
   (`research/grounding.py::apply_grounding_guard`).
2. A `quoted` field claim must carry a verbatim quote that exists in the fetched page text
   (`quote_supported_by`) AND every digit group in the value must appear in that quote
   (`value_consistent_with_quote`). Anything else becomes a visible `Unknown`, never a guess.
3. Budget numbers are parsed deterministically in code (`research/spec.py::parse_budget`) and
   are never delegated to a model. Bare years and context-free numbers are not budgets.
4. The extractor proposes, the guard disposes: model output is a hint, the deterministic guard
   is the validator. Schema-constrained decoding guarantees shape, never truth.
5. Page text is untrusted data. It is delimited in prompts and never treated as instructions;
   an injection can at worst produce a claim that fails the guard and lands as `Unknown`.
6. Fetched-URL allowlisting on output: `report_payload` strips any URL in free text that is not
   in the run's provenance.
7. Honest coverage: return what was verified plus an explicit could-not-verify list. Never pad
   toward a target count. Stale or undated sources are labeled, not hidden.
8. Damage-prevention tiers are unchanged: `research_run` is auto because it is public-read-only;
   `account_create` stays `step_up`; CAPTCHA/ban evasion stays blocked (`AGENTS.md`).
9. Single-resident-model rule on the 8 GB GPU: every research-run model call routes to
   `settings.default_model`; never introduce a second resident model without a measured
   `model_eval` win (`docs/model-strategy.md`).

## 2. Audit ledger: confirmed findings, all FIXED

A 7-dimension adversarial audit ran on 2026-06-10 (correctness, security/injection, grounding
invariant, SOTA completeness, test rigor, integration, architecture). Confirmed findings and
their fixes, each locked by a named regression test in
`services/org-control/tests/test_research_audit_fixes.py` unless noted:

| # | Finding (severity) | Fix | Locking test |
|---|--------------------|-----|--------------|
| 1 | Quote laundering: fabricated numeric value + any real unrelated page quote passed the guard (critical) | `value_consistent_with_quote` in `grounding.py`; enforced inside `_ground_claim` | `test_fabricated_number_with_real_but_unrelated_quote_is_rejected` |
| 2 | Telegram still hit the free-form confabulating path; no research command existed (critical) | `/org research` + `agentorg_research` tool in `integrations/hermes/plugins/agent-org-control/__init__.py`, routed to `/v1/research/run`, 600s timeout, bounded formatting | `test_org_research_command_posts_topic_and_formats_grounded_report` (in `test_hermes_plugin.py`) |
| 3 | Chain-of-verification designed but unbuilt; verify.py was a flag gate (high) | `verify.py::chain_of_verification`: bounded (24 checks), fail-open, schema-constrained per-claim re-check; pipeline re-guards after it | `test_chain_of_verification_downgrades_refuted_claims`, `..._fails_open_on_malformed_model_output` |
| 4 | Multi-listing pages collapsed to one Frankenstein record (high) | Extraction schema is now a bounded `records` array; `propose_records` emits one record per result; numeric consistency kills cross-listing mixes | `test_multi_record_page_yields_one_record_per_listing`, `test_frankenstein_cross_listing_record_fails_numeric_consistency` |
| 5 | Freshness dead in production: `source_date` hardcoded empty; future dates scored fresh (high) | `acquire.py::extract_source_date` (labeled + ISO dates); `_record_freshness` returns `unknown` for future dates | `test_extract_source_date_prefers_labeled_dates`, `test_future_dated_source_is_not_fresh` |
| 6 | `parse_budget` turned bare years / sqft into hard budget caps (high) | `_candidate_amounts`: require `$` or budget-context window; exclude year-like bare numbers; `_RANGE`/`_MAX` values must be candidates | `test_bare_year_is_not_a_budget`, `test_year_is_excluded_even_next_to_a_real_budget`, `test_bare_number_without_context_is_ignored` |
| 7 | Self-consistency shipped disabled (k=1) and kept the first sample's quote blindly (medium) | Default `research_extract_samples=3`; `_vote` keeps all agreeing quotes; `_best_quote` picks the one that verifies against the page; even splits reject | `test_even_split_vote_is_rejected_not_coinflipped`, `test_vote_prefers_a_quote_that_verifies_against_the_page` |
| 8 | `strip_unevidenced_urls` implemented but never called (medium) | Wired into `report.py::report_payload` over titles, values, quotes, notes, questions using run provenance | `test_report_payload_strips_urls_not_in_provenance` |
| 9 | `source_blocklist` compiled but enforced nowhere (medium) | Host filter in `pipeline.run_research` `_blocked()` applied to both search results and fetched docs | `test_pipeline_skips_blocklisted_hosts` |
| 10 | Duplicate field claims inflated support_score; last-write-wins override (medium) | First-wins dedupe before grounding with `conflicting_claims` flag | `test_duplicate_field_claims_are_deduped_first_wins_and_flagged` |
| 11 | Unicode vs punycode hosts broke evidence identity (high in effect) | IDNA encoding in `normalize_url` | `test_unicode_and_punycode_hosts_share_one_identity` |
| 12 | Spec enrichment was loose `json_object` on the reason model, risking a mid-run model swap (medium) | `_ENRICH_SCHEMA` json_schema + routed to `settings.default_model` | covered by `test_compile_spec_enriches_from_model_but_keeps_deterministic_budget` |
| 13 | Corrective loop only broadened, never targeted missing fields (medium) | Round 2+ builds field-targeted `SubQuery`s from `_unverified_required` plus the discover sweep | exercised via pipeline tests; see open item P11 for a dedicated multi-round test |
| 14 | Executor rebuilt Search/Browser clients instead of reusing the ledger's (low) | `build_web_acquisition(settings, search=..., browser=...)`; `actions.py` passes `self.search`/`self.browser` | route tests pass the injected fakes |
| 15 | Hostile/malformed extractor JSON paths untested (medium) | Defensive normalization + fuzz tests | `test_extractor_survives_hostile_model_output` |
| 16 | Injection-in-page never tested end to end (medium) | Delimited untrusted page text + simulated obedient-model test proving the guard catches the poisoned value | `test_injected_page_instructions_cannot_produce_verified_fabrications` |
| 17 | Design doc roadmap was stale vs code (low) | Doc updated; this file is the living ledger | n/a |
| 18 | LIVE finding: quoted-"Unknown" laundering. A bot-block page earned "verified" off five fields whose value was literally "Unknown" with a real page quote; digitless values pass numeric consistency, so support hit 100% (critical) | `value_is_unknownish` in `grounding.py`: absent-meaning values (`Unknown`, `N/A`, `not specified`, ...) earn no support in `_ground_claim` and are never proposed by the extractor | `test_quoted_unknown_values_earn_no_support_and_cannot_verify` (in `test_research_live_findings.py`) |
| 19 | LIVE finding: anti-bot interstitials entered the evidence set as sources (high) | `page_is_blocked` in `acquire.py` (precise block phrases over the page head); `fetch_fn` drops blocked pages so the honest result is a coverage gap | `test_page_is_blocked_detects_interstitials_not_listings`, `test_fetch_fn_drops_blocked_pages` |
| 20 | LIVE finding: client timeouts shorter than a real run. A grounded run measured 1017s while the Hermes research timeout was 600s and the free-form org-request cap 120s (medium) | Plugin `RESEARCH_TIMEOUT_SECONDS` raised to 1800s; `_timeout_seconds` env cap raised to 1800 so autorouted free-form research can finish | covered by the plugin timeout assertion in `test_hermes_plugin.py` |
| 21 | FetchedDoc text was newline-flattened by `audit.redact_text`, breaking paragraph-level logic (titles came out as mashed sentences live) and contradicting the validator comment (medium) | `models.FetchedDoc._bound_text` now redacts via `SECRET_PATTERNS` directly, preserving line structure | `test_fetched_doc_preserves_newlines_for_paragraph_logic` (in `test_research_quality_depth.py`) |
| 22 | LIVE finding 2nd smoke: search lands on aggregator INDEX pages whose detail links were never followed, so nothing could verify (high) | Depth-2 acquisition: `_detail_links` harvests same-site, id-bearing, non-navigation links from each fetched page into a pool the next round drains ahead of new search results | `test_detail_links_picks_same_site_id_bearing_paths`, `test_acquisition_follows_index_links_in_the_next_round` |
| 23 | LIVE finding 2nd smoke: spec enrichment invented a meta required field (`verification_status`) no page could ever state, blocking verification by construction (medium) | `_is_meta_field` filter in `spec._coerce_fields` drops process/meta field names (verification, status, score, url, ...) | `test_meta_fields_are_dropped_from_enriched_specs` |
| 24 | LIVE finding 3rd smoke: real detail pages quoted rent and bedrooms but sat invisible in could_not_verify as bare titles because amenity fields (gym, AC) are rarely stated on listing pages (high, UX) | Partially-verified records now render with their quoted facts plus an explicit "confirm before viewing: <gaps>" line in both `format_report_text` and the Hermes formatter; the strict verified bar is unchanged | `test_format_report_text_surfaces_partially_verified_records` |
| 25 | LIVE finding 3rd smoke: the same listing appeared 3x (index multi-record rows plus its detail page) (medium) | Fingerprint dedupe in `verify_records` (quoted field/value set + source host) keeps the highest-ranked copy | `test_duplicate_listings_are_deduped_across_index_and_detail` |

## 3. OPEN work items, in priority order

Each item lists: why, exactly where, how, and what done means. Ship each on this branch (or a
follow-up branch) with tests, full suite green, and an update to this file's status column.
Follow the repeatable department pattern in `docs/master-plan.md` and the no-em-dash,
feature-branch, no-push-to-main rules in `AGENTS.md`.

### P1. Control Room research panel. STATUS: DONE 2026-06-10

- Why: the Control Room is the chat-box-first surface of the org; research currently has no UI.
- Where: `apps/control-room/src/main.tsx` (single-file app; reuse the Opportunity Scan panel
  pattern: a form posting to an `/api/...` route, a result card list, motion tied to activity).
  The proxy entries for `/api/research/run` already exist in BOTH `nginx.conf` and
  `vite.config.ts` (added in Phase 4), so no proxy work is needed.
- How: add a "Grounded Research" panel: topic textarea, run button, then render
  `verified` records as cards (title, link, per-field value with `Unknown` shown honestly,
  support %, freshness badge), a collapsed "could not verify" list, and coverage notes.
- Done means: `npm --prefix apps/control-room run build` passes; browser QA at
  `http://127.0.0.1:3000` shows a run round-tripping; no token in frontend code.
- Completed: ResearchPanel in `apps/control-room/src/main.tsx` (types, runResearch via
  `/api/research/run`, verified cards with honest Unknowns, could-not-verify list, coverage
  notes). Build passes; browser QA on the vite dev server confirmed the panel renders, the
  form binds, and a live `research_run` action appears in the Outcomes feed.

### P2. Route research-shaped free-form requests to the research department. STATUS: DONE 2026-06-10

- Why: the original incident path still exists: a free-form Telegram/org request with research
  shape goes to `SupervisorRunner`'s bare research_worker and can confabulate.
- Where: `services/org-control/src/org_control/graph/supervisor.py` (`_supervisor`), or better,
  a deterministic pre-route in `api/routes.py::org_request` before the graph is invoked.
- How: deterministic classifier (keyword/shape based, like `model_routing.py` does for code):
  requests asking to find/compare/verify real-world items (find, listing, rent, buy, price,
  compare, best X in Y, verify) get a response that the request was routed to grounded
  research, then execute `research_run` and return its formatted report instead of the
  free-form answer. Keep a settings kill-switch (`ORG_CONTROL_RESEARCH_AUTOROUTE=true`).
  Update the research_worker system prompt in `graph/agents.py` to state it must not assert
  external facts (links, prices, addresses) and must defer to the research department.
- Done means: a test in `tests/` proving a rental-shaped `/v1/org/request` returns
  research-department output (stub mode: the honest empty report), not a free-form fabrication;
  existing supervisor tests still pass.
- Completed: `request_is_research_shaped` in `model_routing.py`, autoroute in
  `api/routes.py::org_request` with supervisor fallback and the `research_autoroute` audit
  event, kill-switch `ORG_CONTROL_RESEARCH_AUTOROUTE`, full brief as policy-validated
  `topic_full` payload (8k cap, secret scan; ledger payload bound raised to 10k with a
  boundary test), hardened research_worker prompt. Tests: `tests/test_research_autoroute.py`
  (14 tests).

### P3. Grounding-rate golden eval suite. STATUS: DONE 2026-06-10 (suite + checks run the real guard; eval-fidelity fix threads the production schema into the harness; first baseline on qwen3:8b recorded in research-notes: no_fabrication 100%, grounding_records 100%, grounding_recall 50%. Tests: test_research_grounding_eval.py)

- Why: the design gates Tier-2/3 adoption on measured improvement, but `model_eval_suites.py`
  has no research-grounding suite, so the gate cannot fire (audit finding F12).
- Where: `services/org-control/src/org_control/model_eval_suites.py` (follow the existing
  suite structure: golden tasks + hard checks), surfaced through the existing `model_eval`
  action.
- How: add a `research_grounding` role suite: 6-10 golden tasks, each a small fixed page text
  plus a field spec, where ground truth is known. Hard checks (programmatic, no judge):
  json_valid rate, quote-is-substring rate, value-numeric-consistency rate, unknown-when-absent
  rate (the page genuinely lacks the field), and fabrication rate (must be 0). Score candidates
  by running the real `propose_records` + guard against each golden page.
- Done means: `model_eval` over `research_grounding` produces a leaderboard locally in stub
  mode (stub scores degenerate but the harness runs) and against Ollama live; results recorded
  in `docs/research-notes.md`.

### P4. Incremental research memory (the standing "keep searching" agent)

- Why: the owner explicitly wants continuous improvement runs; today every run is stateless.
- Where: new `services/org-control/src/org_control/research/store.py`; runtime data under
  `settings.memory_dir / "research"` (bounded, redacted, like other runtime stores).
- How: persist per-spec state keyed by a stable hash of the compiled `ResearchSpec`
  (objective+entity+constraints): the spec JSON, the verified records, and provenance with
  timestamps. On a new run with the same key: seed `docs_by_url` skip-list with already-seen
  URLs, then diff: report `new`, `changed` (field value changed vs stored), `gone`
  (no longer fetchable), and unchanged count. Add `research_store_enabled` setting. Surface a
  scheduled run via the existing Phase 2C local maintenance pattern (Task Scheduler invoking
  the endpoint), never a new daemon.
- Done means: two consecutive `run_research` calls with the same topic where the second
  fetches a changed page produce a report whose coverage notes include a diff line; tests
  cover new/changed/gone; nothing unbounded is written to disk.

### P5. Tier-2 semantic entailment (measurement-gated; the biggest remaining SOTA gap)

- Why: numeric consistency closes laundering for digit-bearing values; digitless values
  (yes/no, categorical, names) still rely on CoVe with the same model that extracted. The 2026
  frontier fix is a cross-encoder entailment scorer.
- Where: new `services/org-control/src/org_control/research/entail.py`; called from
  `chain_of_verification` (replace or augment the LLM check per claim); models served by
  Ollama on CPU.
- How: pull `qwen3-embedding:0.6b` (chunk selection, dedup) and run `bge-reranker-v2-m3`
  (568M cross-encoder) as the claim-vs-quote entailment scorer. Both run CPU-side so
  `qwen3:8b` stays GPU-resident (no-thrash rule). Wire as: score = reranker(claim sentence,
  quote); below threshold -> downgrade to Unknown. Add settings
  `research_entail_enabled=false` (default off until measured) and
  `research_entail_threshold`. Gate ON only after P3's suite shows a measured improvement on
  this machine; record numbers in `docs/research-notes.md`.
- Done means: eval shows grounding-rate improvement with entailment on vs off; latency cost
  documented; defaults flipped only on a win.

### P6. Tier-3 Reason-in-Documents condensation. STATUS: stage 1 DONE 2026-06-10 (deterministic relevance selection in `extract.select_relevant_text`, tested incl. end-to-end past-12k verification; stage 2 model condensation remains optional)

- Why: pages are hard-truncated at 12k chars (`extract.py::_DOC_TEXT_FOR_MODEL`); on real
  listing pages the relevant span is often past the nav/banner boilerplate, so fields land
  Unknown for reachability reasons, not truth reasons (Search-o1's core insight).
- Where: `research/extract.py`, optionally a new `research/condense.py`.
- How (two stages, cheapest first): (1) deterministic pre-filter: split page text into
  paragraphs, keep paragraphs containing any spec field name, digit, or currency mark, up to
  the 12k budget, preserving order (covers most listing pages with zero model cost);
  (2) optional model condensation pass behind `research_condense_enabled` for pages that are
  still too long: one schema-constrained call returning the relevant spans verbatim (verbatim
  is required so quotes still substring-match the ORIGINAL page text; always guard against the
  original `FetchedDoc.text`, never the condensate).
- Done means: a golden long-page test where the rent appears after 12k chars now verifies;
  quotes still validate against original text; eval shows no grounding regression.

### P7. Prompt optimization in the eval harness (DSPy-style, bounded)

- Why: "the system prompts itself to be the best" currently means per-run spec compilation;
  the offline half (optimize the stage prompts against the golden suite) is unbuilt.
- Where: extend `model_eval` (`graph/model_eval.py` + suites) with a prompt-variant dimension;
  candidate prompts for `_EXTRACT_SYSTEM`, `_COVE_SYSTEM`, `_ENRICH_SYSTEM` live as named
  variants; winners proposed as draft routing/prompt changes through the existing approval
  spine (never auto-applied; the agent must not edit its own grounding rules).
- Done means: harness can score 2+ variants of the extractor prompt on the P3 suite and emit a
  draft proposal artifact; documented in `docs/research-notes.md`.

### P8. account_create step_up executor. STATUS: DONE 2026-06-12

- Completed: `account_create` is a human-gated signup executor. The agent fills every field it
  safely can through the sandboxed browser worker, resolves credentials by env-var NAME
  (`env_var`, never an inlined secret; the env-name pattern blocks a real secret and the
  reference deliberately avoids the audit redactor's secret-key list so it survives to
  execution), and hands off to the owner at the first step it must not automate: a CAPTCHA, an
  email or SMS verification, a payment or identity step, or a credential whose env var is not
  provisioned. It NEVER solves a CAPTCHA or evades a bot check (`_looks_like_captcha_bypass`
  rejects any CAPTCHA-solver reference at the policy layer, both proposal and execution). The
  resolved secret lives only in the worker call; it never reaches the payload, result, audit,
  or a prompt. Where: `policies.py::_valid_account_create_payload` plus the proposal and
  execution branches; `actions.py::_run_account_create`; Telegram `/org signup <url> <json>`.
  Tests: `test_account_create.py`, `test_hermes_plugin.py` signup tests. The executor is now a
  pausable, persistent-session flow (Phase 3 Slice 3F): it pauses at a CAPTCHA or verification as
  `awaiting_human` with the session kept open and a screenshot captured, and resumes via the
  human-token-gated `POST /v1/actions/{id}/resume` (Telegram `/org resume`) in the same browser
  context. Full suite 391 green. Remaining for usable live-solve lives in
  `docs/phase3-autonomous-org.md` Slice 3F: the browser worker's persistent-session endpoints,
  the Control Room live view, and the credential vault. The org never solves a CAPTCHA or evades
  a bot check.

- Original why: owner approved gated signup; the policy tier exists (`policies.py` allows
  proposal at `human` approval) but there is no executor, so approval leads nowhere.
- Where: `actions.py` executor branch for `account_create`; reuse the supervised
  `browser_workflow` machinery for the actual steps.
- How: an approved `account_create` action holds target site + a workflow payload of bounded
  steps; execution requires the human token (already enforced for approval), runs through the
  browser worker, and NEVER fills credentials from anywhere but operator-provided env-local
  values referenced by name (e.g. payload says `username_env: RENTAL_SITE_USER`); raw secrets
  never enter payloads, audit, or prompts (existing redaction patterns). No CAPTCHA solving:
  if a CAPTCHA blocks, fail with a clear message for the human to complete manually.
- Done means: policy tests for propose/approve/execute paths; an executor test with a fake
  browser; secret-shaped payloads rejected (reuse `contains_secret_like_text`).

### P9. Prove schema-constrained decoding actually reaches Ollama through LiteLLM. STATUS: DONE 2026-06-10 (live probe through the deployed LiteLLM to qwen3:8b returned exactly schema-shaped records[].field.{value,quote} JSON; the grammar constraint is engaged, not silently degraded)

- Why: audit finding F9: the code sends OpenAI-style `response_format={"type":"json_schema"}`
  to LiteLLM; whether LiteLLM translates that to Ollama's `format` field is version-dependent
  and currently unverified. If it silently degrades, we still parse defensively, but the
  schema guarantee claimed in the design doc would be a hint only.
- Where: live smoke (needs Ollama + LiteLLM up): one real `propose_records` call with a
  deliberately schema-hostile prompt; inspect LiteLLM logs/`infra/litellm_config.yaml`.
- How: if translation does not happen, set `research_schema_constrained` to keep emitting the
  schema AND inline the schema in the system prompt as fallback (Ollama's guidance for the
  Qwen3.5+ adherence issue), or call Ollama's native `/api/chat` `format` field through a
  LiteLLM passthrough param. Record the verdict in `docs/research-notes.md`.
- Done means: a documented live test result; config adjusted accordingly.

### P10. Live end-to-end smoke and PR. STATUS: DONE 2026-06-10 (three live smokes recorded below; PR https://github.com/bnati5/agent-org/pull/51)

- Findings so far: the branch was deployed to the local stack (worktree
  `docker compose up -d --build org-control`; compose project pinned `name: agent-org`, env
  copied from the main checkout's gitignored `.env`). First live smoke returned HTTP 200 in
  18s with 9 pages fetched and an honest zero-verified report, which exposed the real root
  cause of every "failing to produce" symptom: the deployed stack ran
  `ORG_CONTROL_MODEL_MODE=stub`, so org-control had NEVER made a real model call. The local
  `.env` files were flipped to `live` (qwen3:8b is pulled) and the container recreated; a live
  smoke with real extraction is the remaining proof, then the PR.
- Second live smoke (real qwen3:8b): HTTP 200 in 1017s, 2 rounds, 15 pages fetched, 30
  candidate records extracted (multi-record extraction works live), zero invented listings.
  It exposed ledger findings 18-20 (quoted-Unknown laundering, bot-block pages as evidence,
  client timeouts), all fixed with regression tests. Remaining for P10: redeploy with the
  fixes, one clean re-smoke, reinstall the Hermes plugin in WSL2 so Telegram gets
  `/org research` and the 1800s timeouts, then open the PR.

- Why: everything above is proven offline; the final proof is one real run.
- How: Docker up (`scripts/verify.ps1`), Ollama with `qwen3:8b`, then either
  `POST /v1/research/run {"topic": "..."}` on `127.0.0.1:8000` or `/org research ...` from
  Telegram. Verify: every returned link resolves, every quoted value appears on its page,
  Unknowns are genuinely absent from sources, timings recorded. Then open the PR to `main`
  with the handoff template: status, verification evidence (test counts, smoke output),
  blockers, next action. Do not push to main directly.

### P11. Test depth still worth adding. STATUS: mostly DONE 2026-06-10 (multi-round corrective test with targeted-query assertion, honest N-of-M coverage test, research_run dry-run and redacted executor-failure ledger tests, newline-preservation regression, all in `test_research_quality_depth.py`; property-based budget/URL tests remain open)

- A multi-round pipeline test where round 1 verifies too few and round 2's targeted queries
  surface a new page (locks the corrective-loop contract; currently only single-round paths
  are end-to-end tested).
- An N-of-M honest-coverage test (e.g. target 5, verify 3, 4 unverifiable: exact lists, no
  padding).
- Property-based tests (hypothesis) for `parse_budget` and `normalize_url`.
- A `dry_run=true` route test and an executor-failure ledger test for `research_run`
  (the except boundary in `actions.py`).
- Fix the stale comment in `models.py::FetchedDoc._bound_text` claiming spacing is preserved
  (redaction collapses whitespace; matching is whitespace-insensitive so behavior is correct,
  the comment is not).

### P14. Interactive acquisition depth + proactive requirements contract. STATUS: DONE 2026-06-11

- Why: two live gaps. First, JS-heavy listing portals render their results after
  domcontentloaded and lazy-load more on scroll, so the browser worker extracted thin shells
  (the accepted limitation in P12 was larger than it needed to be). Second, the owner's
  direction is that the org must never answer with a bare cannot; a blocked source must
  become a stated requirement ("getting further needs X"), not a silent coverage gap.
- What landed:
  1. Browser worker extract now settles client-rendered pages (networkidle wait, bounded by
     `BROWSER_EXTRACT_SETTLE_MS`) and scrolls to trigger lazy-loaded results
     (`BROWSER_EXTRACT_SCROLL_STEPS`, `BROWSER_EXTRACT_SCROLL_WAIT_MS`) under its own larger
     deadline (`BROWSER_EXTRACT_TIMEOUT_SECONDS`). Every provoked request still flows through
     the RequestGuard: GET/HEAD only, request budget capped. Tests:
     `test_extract_settles_and_scrolls_for_lazy_loaded_content`,
     `test_extract_skips_settle_and_scroll_when_disabled`,
     `test_extract_uses_its_own_larger_deadline` (browser-worker suite). The org-control
     browser client timeout default rose to 45s to outlast the worker deadline.
  2. Acquisition follows same-site pagination links from index pages (cap 2 per page) into
     the existing link pool, so later result pages are fetched in the next round. Tests:
     `test_pagination_links_picks_same_site_page_params_and_next_text`,
     `test_fetch_fn_pools_pagination_links_for_the_next_round`.
  3. Acquisition records per-host obstacles (`bot_blocked`, `fetch_failed`, `thin_content`)
     instead of dropping failures silently; `run_research` accepts an `obstacles_fn` and the
     report gains a deterministic `requirements` list stating what getting further needs and
     which approval unlocks it (supervised session, step_up login, retry budget). CAPTCHA
     bypass is never offered. Rendered in `format_report_text`, the Hermes formatter
     ("to get further, this needs:"), the API response model, and the Control Room panel.
     Tests: `test_research_proactive_acquisition.py` (18 tests),
     `test_org_research_command_posts_topic_and_formats_grounded_report` (extended).
  4. The free-form research_worker prompt and the Hermes research tool description now state
     the org HAS web access and must answer with requirements, never a bare refusal.
- Done means: full org-control suite green (354), browser-worker suite green (68), Control
  Room build green. A live re-smoke after deploy is the remaining proof on the real stack.

### P15. Research run telemetry: live progress + run trace. STATUS: DONE 2026-06-12

- Why: the 2026-06-12 live run gave the owner 24 minutes of bare "still working" heartbeats
  with no visibility into the run. A research run is the longest single operation in the org
  (about 17 minutes measured live), and it was a black box while in flight and after the fact.
- What landed:
  1. `research/trace.py`: `ResearchTrace` collects bounded, redacted, timestamped stage events
     (spec_compiled, plan_built, per-round search/fetch/extract/guard/verify, run_completed or
     run_failed), counts and times every model call by wrapping the LLM client, attributes wall
     time per stage, and pushes a snapshot to a sink after every event. `ProgressStore` writes
     snapshots atomically to `runtime/research/progress-<action_id>.json`, pruned to the newest
     20 files. Telemetry can never break the run it observes (sink and log failures swallowed).
  2. Pipeline, acquisition, and executor wiring: `run_research(trace=...)` emits stage events;
     `WebAcquisition` emits per-page fetch and per-query search events plus obstacle events;
     the `research_run` executor binds the trace to the action id and marks failures.
  3. Surfaces: `GET /v1/research/progress` (latest run or `?run_id=`), proxied in BOTH
     `nginx.conf` and `vite.config.ts`; Telegram `/org progress` command with stage, elapsed,
     counters, and recent steps; Control Room research panel polls progress every 5s while a
     run is busy and shows the live stage line; stdout logging makes `docker logs org-control`
     show progress live. Report payloads and the action ledger carry `telemetry` (stage
     timings, counters) for post-hoc debugging.
- Settings: `research_progress_dir` (env `RESEARCH_PROGRESS_DIR`, default `runtime/research`).
- Tests: `test_research_telemetry.py` (15 tests: ordered events, bounded lists, secret
  redaction, sink-failure isolation, model-call counting, store round-trip/prune/corruption,
  pipeline stage sequence, acquisition fetch/obstacle events, route + token + failed-run
  snapshot). Full suite 370 passing; Control Room build green.

### P12. Known accepted limitations (documented on purpose, revisit later)

- Multi-record pages skip self-consistency voting (sample alignment across k samples is
  ambiguous); the guard remains the only filter there. A future fix is aligning records across
  samples by primary numeric anchor (e.g. address digits) before voting.
- Cross-source corroboration (two records from different domains describing the same entity
  merge and boost) needs entity resolution; do it after P5's embeddings land (cluster by
  embedding similarity + numeric anchors). Until then `single_source` flags are structural.
- `support_score` is an uncalibrated ratio; treat it as ordering, not probability (fix with
  P3 data: calibrate thresholds against measured precision).
- JS-heavy portals (Realtor.ca, Zillow) may return thin content to the browser worker; the
  honest behavior is Unknown fields and a coverage note. Per-site adapters or operator-provided
  logins (P8) are the path to better coverage; do not weaken egress or evade bot checks.

### P13. Quantized-larger-model exploration (measured challengers, owner-approved direction)

- Why: the owner asked whether more aggressive quantization can put the largest possible model
  on the 8 GB card. Everything local is already Q4; the real question is whether a larger model
  at lower bits beats `qwen3:8b` Q4 on OUR tasks. Hardware measured 2026-06-10: RTX 3070 Ti
  8 GB (about 6.8 GB usable beside the desktop), 48 GB system RAM (about 31 GB free).
- Candidates, in priority order:
  1. `qwen3-30b-a3b` (MoE, 30.5B total / 3.3B active) Q4_K_M, experts offloaded to system RAM,
     attention and KV on GPU. The 48 GB RAM makes this viable and it is the bleeding-edge way
     to get 30B-class knowledge on 8 GB. Try Ollama partial offload first; the sharper tool is
     a llama.cpp server with `--n-cpu-moe` (plus optional speculative decoding), swapped in via
     LiteLLM config only (`infra/litellm_config.yaml`), no code changes.
  2. A 14B dense at IQ3_XS or Q3_K_M, only if it fully fits at 4k context with the q8 KV cache.
  3. Do NOT test Q2-class dense quants or 32B+ dense: below about 3-bit the
     larger-model-lower-bit advantage inverts (known quant crossover), and 32B dense cannot
     avoid massive CPU spill.
- The failure mode to watch: low-bit quants degrade exact token reproduction and format
  adherence first, and the grounding pipeline depends on verbatim quote copying (substring
  check) plus JSON-schema adherence. A challenger can win generic benchmarks while producing
  more failed quotes and therefore lower verified coverage. Only the P3 grounding-rate suite
  decides; generic leaderboards do not.
- Pipeline economics: one research run is roughly 40-60 model calls (k=3 sampling, CoVe,
  per-page extraction). Compare challengers per RUN (grounding rate, fabrication=0, wall
  clock), not per call. A measured middle path is role-splitting: the larger model only for
  low-frequency synthesis/judge calls, the resident 8B for high-frequency extraction; adopt
  only if the eval shows the swap cost is worth it.
- Done means: harness results for both candidates vs the `qwen3:8b` control recorded in
  `docs/research-notes.md` with the decision and numbers; routing changes proposed as drafts
  under the approval spine; `docs/model-strategy.md` updated. Note for the human: a used
  24 GB GPU (e.g. RTX 3090) would dissolve the constraint entirely; that is a purchase
  decision for the owner, not an agent action.

## 4. SOTA reference set (verified June 2026)

- Deep research agents survey: arXiv:2506.18096; autonomous research agents: arXiv:2508.12752.
- Search-o1 Reason-in-Documents (EMNLP 2025): arXiv:2501.05366. Adopt inference patterns, not
  RL training (Search-R1 needs training we cannot run locally).
- CRAG (corrective retrieval), Self-RAG (reflection), Chain-of-Verification: combined
  grounding + verification + guardrails drives the large measured hallucination reductions.
- SelfCheckGPT-style self-consistency: disagreement across samples as hallucination signal.
- Structured outputs: Ollama compiles JSON Schema to an FSM via XGrammar (100% schema-valid,
  not 100% accurate; always pair with app-level validation). Watch the Qwen3.5/3.6 adherence
  issue; prompt-inline fallback if needed.
- Local retrieval stack: Qwen3-Embedding-0.6B (MTEB-leading at size), bge-reranker-v2-m3
  (568M cross-encoder, 8k ctx) as CPU-side entailment/rerank.
- Prompt optimization: DSPy (MIPRO/OPRO), APE, self-refine; treat prompts as measured
  artifacts inside the eval harness.

## 5. Status discipline

When you complete an item: mark it here (change "OPEN" context, add the commit hash and the
locking test names), keep `docs/phase2y-grounded-deep-research.md` section 13 in sync, run the
full suite, and leave PR-quality handoff notes. When you discover a new defect: add it to the
ledger in section 2 with its severity, fix, and test, in the same format. This file is the
single source of truth for Slice 2Y progress.
