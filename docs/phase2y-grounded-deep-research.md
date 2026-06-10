# Slice 2Y: Grounded Deep Research Department

This is the design north star for turning Agent Org into a state-of-the-art, verification-first
deep research system. It exists because a real Telegram run (a Toronto rental search on
2026-06-09) returned fully fabricated listings: invented addresses, truncated non-URLs, a wrong
year, and the model's own admission "All data is simulated based on user criteria." That is a
correctness failure, not a formatting failure, and it is the single most important thing to fix
before the org is trusted with real-life decisions.

The mandate from the user is explicit: optimize for quality and accuracy, not speed; take as long
as needed; gather the best free data the system can, verify accuracy and timeliness, and let the
system prompt itself to be the best for the task. This document is how we do that within the real
constraints (one 8 GB GPU, local-first, free tooling) and within the non-negotiable
damage-prevention boundaries in `AGENTS.md`.

## 1. Root cause of the rental incident

Three independent gaps, all in the current code:

1. The Telegram chat model (Hermes) composes answers from its own weights. When handed a
   25-field listing schema it fills every field whether or not it has data. Nothing forces it to
   only state facts that appeared in a tool result.
2. The one tool that fetches real data, `/v1/search` (`org_control/search.py`), returns at most
   five SearXNG result snippets (`title`, `url`, `content` capped at 600 chars). There is no
   field for rent, square footage, AC, gym, floor, or facing direction anywhere in the pipeline.
   Structured listing data is never acquired, so the model invents it.
3. The free-form path (`/v1/org/request` to the supervisor) has no web access at all. The
   "research worker" in `graph/agents.py` is a bare LLM completion with the prompt "You are a
   research worker. Return concise facts and constraints," and `graph/supervisor.py` never calls
   `SearchExecutor`. That route is pure confabulation by construction.

The fix is not a better prompt alone. It is an architecture where every claim is bound to fetched
evidence, evidence is verified and dated, and anything unverifiable is reported as `Unknown`
rather than invented.

## 2. Design principles (the invariants)

These hold for every research run and are enforced in code, not left to model goodwill.

- Provenance is mandatory. Every fact in the output traces to a specific source URL plus a short
  verbatim quote from the fetched page and a `fetched_at` timestamp. A fact with no supporting
  quote is not an `Unknown`-by-accident; it is `Unknown`-by-rule.
- Grounding guard at the boundary. The synthesis output passes through a deterministic guard that
  strips any URL not present in the acquired evidence set and downgrades any field lacking a
  supporting quote to `Unknown`. The model cannot smuggle an invented address or link past it.
- Freshness is a first-class signal. Every record carries `fetched_at` and, where available, a
  source-declared date (listing posted/updated). Records outside the requested freshness window
  are flagged stale and de-ranked, never silently presented as current.
- Verify before synthesis, not after. Cross-source verification and a chain-of-verification pass
  run on the structured records before any prose is written. Synthesis reads only verified
  records.
- Honest coverage. If the system found three verified options, it returns three, plus an explicit
  "could not verify" list. It never pads to a target count with weaker or invented matches. Silent
  truncation and silent invention are both failures.
- Self-prompting, bounded. The system compiles the user request into a typed `ResearchSpec` and a
  task-specific system prompt. Prompt optimization is allowed but stays inside the eval harness
  and the approval spine; the agent never rewrites its own safety rules.
- Boundaries are not negotiable for capability. Public reads run auto. Account creation,
  CAPTCHA/bot-block evasion, posting, and money stay behind `step_up` or `blocked` exactly as
  `AGENTS.md` defines. Capability is bought with better engineering, not by crossing those lines.

## 3. State-of-the-art basis

The architecture is a synthesis of current deep-research and grounding literature, adapted to a
local single-GPU deployment.

- Canonical deep-research decomposition (query planning, information acquisition, memory
  management, answer generation) and the ReAct plan-execute-reflect loop with dynamic
  self-correction. See "Deep Research Agents: A Systematic Examination and Roadmap"
  (arXiv:2506.18096) and "Deep Research: A Survey of Autonomous Research Agents"
  (arXiv:2508.12752).
- Verification-centric design: cross-source verification as a primary stage, not an afterthought.
  See "Marco DeepResearch: Verification-Centric Design" and "Self-Optimizing Multi-Agent Systems
  for Deep Research."
- Retrieval correctness: Corrective RAG (CRAG) evaluates retrieved evidence and triggers more
  retrieval when support is insufficient; Self-RAG adds reflection on whether an answer is
  supported by its context; Chain-of-Verification (CoVe) generates and independently answers
  verification questions, then revises. Combining grounding plus verification plus guardrails is
  what drives the large measured hallucination reductions in the 2024-2026 surveys.
- Proven open-source pipeline shape: GPT-Researcher's planner to parallel executors to publisher,
  and Stanford STORM's perspective-driven question generation. We mirror the planner/executor/
  verifier/publisher split.
- Self-prompting and prompt optimization: DSPy (MIPRO/OPRO), APE, and self-refine show that
  prompts can be treated as optimizable artifacts. We adopt the typed-program-with-optimizer
  framing (DSPy-style) so the "prompt itself" instruction becomes a measured optimization inside
  the existing `model_eval` harness, not an unbounded self-modification.

## 3.1 Bleeding-edge SOTA hardening within 8 GB (2026)

State of the art is only useful if it fits the one 8 GB GPU and stays free and local. The
techniques below are the current frontier (2026) for exactly that intersection. Each is tiered
by VRAM cost and gated by the measurement loop in `docs/model-strategy.md`: it ships only on a
measured improvement on the real machine, recorded in `docs/research-notes.md`.

Tier 1, zero extra VRAM (pure reliability, implemented):

- Grammar-constrained structured decoding. Ollama compiles a JSON Schema into an FSM and masks
  invalid tokens at sampling time (XGrammar), giving 100 percent schema-valid output. The
  literature is explicit that schema-valid is not the same as accurate, so this is a strong hint,
  not a contract. That is precisely the "extractor proposes, guard disposes" split: the model is
  constrained to emit well-formed field/quote objects, and the grounding guard remains the
  semantic validator. The spec compiler and extractor pass a JSON Schema rather than a loose
  `json_object`, with a settings toggle to fall back to `json_object` if a future model regresses
  on schema adherence.
- Self-consistency (SelfCheckGPT-style). The extractor is sampled k times; a field value is
  accepted only if a majority of samples agree on it. Disagreement across samples is a strong
  hallucination signal, so unstable fields are dropped to `Unknown` before the guard even runs.
  This trades compute for accuracy, which is the user's stated preference (quality over speed),
  and costs no extra VRAM.

Tier 2, small models that coexist on CPU (semantic grounding, designed, measurement-gated):

- Local embeddings: `Qwen3-Embedding-0.6B` (MTEB-leading at its size, instruction-aware, same
  family as the `qwen3:8b` workhorse). Used to select the most query-relevant chunks of a long
  page to feed the extractor, and to dedupe and cluster candidate records.
- Cross-encoder reranker / NLI: `bge-reranker-v2-m3` (568M, 8k context) used as an entailment
  scorer in verification. This upgrades CRAG/CoVe from substring-only grounding to semantic
  entailment: a quote can be present yet not actually support the stated value, and the reranker
  scores claim-versus-evidence support directly. Pairwise entailment is bounded to the top
  records' required fields so it stays cheap.
- Placement decision: embeddings and the reranker run on CPU (the per-run volume is tens of pages,
  not millions), which keeps the 8B fully GPU-resident and preserves the no-thrash rule from
  `docs/model-strategy.md`. They are pulled and benchmarked by the `model_eval` harness before
  becoming a default.

Tier 3, inference pattern, no new model (designed):

- Reason-in-Documents (Search-o1). Before extraction, condense each fetched page to only the spans
  relevant to the spec fields, reducing the noise and hallucination surface a small model has to
  reason over. This is the single biggest small-model quality lever that needs no extra weights.

What stays out of scope, on purpose: RL-trained search agents (Search-R1) need large-scale
training we cannot run locally; we adopt their inference-time patterns (interleaved reason and
search, reflection) but not their training. Model selection across all tiers stays a measured
decision, never a static guess.

## 4. Architecture: the pipeline

A new `research` department in `org-control`, orchestrated by a LangGraph runner that reuses the
documented department pattern (specialized workers, bounded `graph/pool.run_parallel` fan-out, a
tiered action type with a test per decision, an executor, an `org-control` route, a Control Room
surface). On the 8 GB GPU the stages run sequentially against the single resident `qwen3:8b` so
the model never thrashes; fan-out parallelism is over I/O (fetches), not over models.

```
user request
    |
[1] Spec Compiler (self-prompting)  -> ResearchSpec + task system prompt
    |
[2] Planner                          -> sub-queries / sub-targets (per area, per site, per field)
    |
[3] Acquisition (fan-out, I/O bound) -> SearXNG search + browser-worker extract -> RawEvidence
    |
[4] Structured Extraction            -> EvidenceRecord with per-field FieldClaim(+quote,+url,+date)
    |
[5] Grounding Guard (deterministic)  -> drop non-evidenced URLs; unknown-by-rule for unquoted fields
    |
[6] Verification loop (CRAG + CoVe)  -> support score, cross-source check, freshness check
    |     ^----- insufficient support: bounded re-acquire (back to [3]) -----|
    |
[7] Skeptic critic (adversarial)     -> reject stale/unverifiable; one bounded refine loop
    |
[8] Synthesis (publisher)            -> ranked report from VERIFIED records only, cited + dated
    |
[9] Memory (incremental)             -> persist ResearchSpec + verified records for continuous runs
```

Stage [5] is the heart of the fix and the first thing built (Phase 1). It is pure Python, fully
testable offline, and it makes invented addresses and links structurally impossible to output.

## 5. Data model

All Pydantic, all bounded and redacted on the way out, consistent with existing `models.py` style.

- `ResearchSpec`: the compiled task. `objective`, `entities` (what we are finding), `fields`
  (typed schema each result must fill, with `required` and `unknown_ok`), `constraints` (hard
  filters), `preferences` (soft, weighted), `scoring_rubric` (weighted dimensions), `freshness`
  (max age, e.g. 30 days), `source_allowlist`/`source_blocklist`, `max_results`, and
  `task_system_prompt` (the generated, task-specific prompt). Produced by stage [1].
- `FieldClaim`: one field's value plus its evidence. `field`, `value`, `support` in
  {`quoted`, `inferred`, `unknown`}, `quote` (verbatim snippet, bounded), `source_url`,
  `source_date` (optional), `fetched_at`.
- `EvidenceRecord`: one candidate result. `record_id`, `primary_url`, `fields`
  (list of `FieldClaim`), `support_score` (0..1), `freshness` in {`fresh`, `stale`, `unknown`},
  and `flags` (e.g. `missing_required`, `single_source`).
- `VerifiedRecord`: an `EvidenceRecord` after stages [6]/[7] with `verdict`
  in {`verified`, `needs_verification`, `rejected`} and `verification_notes`.
- `ResearchReport`: `spec`, `verified` (ranked), `could_not_verify`, `coverage_notes`,
  `questions_for_user`, `next_search_plan`, and `provenance` (the full evidence URL set with
  fetched_at).

## 6. The grounding guard (Phase 1 core)

A deterministic function with no model call, the enforcement point for the provenance invariant.

Inputs: the draft records produced by extraction/synthesis, and the `EvidenceSet` actually
acquired this run (the set of fetched URLs plus the text spans returned by tools).

Rules:
1. URL allowlist. Any `source_url` or in-prose link not present in the `EvidenceSet` is removed.
   A record whose `primary_url` is not in the set is dropped entirely (this kills
   `https://www.realtor.ca/...` placeholders and invented addresses-as-links).
2. Quote binding. A `FieldClaim` with `support == quoted` must carry a `quote` that is an actual
   substring of the fetched text for its `source_url`. If not, it is downgraded to `unknown`.
3. Unknown-by-rule. A required field with no `quoted` or defensibly `inferred` support becomes
   `value = "Unknown"`, `support = unknown`. No invented value survives.
4. Support score. `support_score = quoted_fields / scored_fields`, with single-source records
   flagged. The score feeds ranking and the verification trigger.
5. Freshness. If `source_date` or `fetched_at` is outside `spec.freshness`, mark `stale`.

This guard is the contract every later stage and every interface relies on. It is the
anti-hallucination invariant expressed as code, with a test per rule.

## 7. Verification loop and freshness (Phase 3)

- CRAG-style sufficiency gate: if a record's `support_score` is below threshold or a required
  field is `unknown`, trigger one more bounded acquisition round targeted at the missing fields
  (re-search, fetch a second source) before giving up. Bounded by `research_max_loops`.
- Chain-of-verification: for the top records, generate 2-4 verification questions (for example,
  "Does the source page state the rent is $X?"), answer each strictly against the fetched text,
  and revise or reject on mismatch.
- Cross-source corroboration: a field corroborated by two independent sources scores higher than a
  single-source field; conflicts are surfaced, not hidden.
- Freshness: parse listing/posted dates where the site exposes them; otherwise rely on
  `fetched_at`. Stale records are de-ranked and labeled.

## 8. Self-prompting (Phase 2 and the optimizer)

Two layers, both bounded:

- Per-run spec compilation. Stage [1] turns the raw request into the typed `ResearchSpec` and a
  task-specific system prompt (the "prompt itself" capability the user asked for). This is a
  normal LLM call with a strict JSON schema and a deterministic fallback, so it is stub-safe and
  testable.
- Offline prompt optimization. The wording of each stage's system prompt is treated as a DSPy-style
  optimizable artifact. Candidate prompts are scored by the existing `model_eval` harness on a
  golden research suite (grounding rate, citation validity, JSON-valid rate, refusal rate). Wins
  are proposed as draft routing/prompt changes under the approval spine. The agent never edits its
  own safety rules or the grounding guard.

## 9. Acquisition and the account boundary

Free, legal data acquisition in priority order:

1. SearXNG meta-search (already wired) for discovery.
2. Browser-worker extract (`/v1/browser/extract`, already wired) for full-page structured
   extraction of the pages SearXNG surfaces.
3. Official and free structured feeds where they exist (sitemaps, RSS, open data, public JSON
   endpoints) via the same public-egress rules.
4. Operator-provided logins: if the user wants results from a site that needs an account, the user
   creates the account and provides the credentials once, stored only in local `.env`, used inside
   the supervised browser session. This gets the data without the agent creating identities.

Explicit boundary decision: the agent does not autonomously create accounts, solve CAPTCHAs, or
evade bot-blocks. `AGENTS.md` classifies account creation tied to identity as `step_up` and
CAPTCHA/ban evasion as `blocked`. Per-site account creation can be exposed later as a `step_up`
action a human approves, but it is never an autonomous step. This is both a legal/ToS guardrail
and, in practice, the more robust engineering choice (anti-bot arms races are brittle; approved
logins and public feeds are stable).

A note on data reality: the major listing portals (Realtor.ca, Zillow, Condos.ca, Padmapper) are
JavaScript-rendered and aggressively anti-bot. Public fetch plus extraction will get partial
coverage. Honest `Unknown` and a stated coverage gap are the correct output when a field cannot be
verified, and the system is designed to say so rather than to invent.

## 10. Model routing on 8 GB

The pipeline is multi-stage but single-resident-model by design. All stages route to `qwen3:8b`
(the measured workhorse in `docs/model-strategy.md`) so the GPU never reloads mid-run. Stages are
sequential; the only parallelism is I/O fan-out over fetches via `graph/pool.run_parallel`. The
`model_eval` harness from Slice 2X picks the best resident model for the research and synthesis
roles and re-validates as new local models ship. No stage requires a second model in VRAM at once.

## 11. Action tiers, policy, and audit

- `research_run` (auto): a public-only search/fetch/extract/verify/synthesize run within an action
  budget. Reversible, no external writes. Audited per stage on the existing spine.
- `account_create` (step_up, deferred): per-site, human-approved, operator-credentialed. Never
  autonomous. Defined now in the doc, implemented only when explicitly requested.
- Every new endpoint is added to both `apps/control-room/nginx.conf` and
  `apps/control-room/vite.config.ts` per the standing rule, with a test per policy decision.

## 12. Continuous and incremental research

The user asked for a standing "continuously search for a better option" agent. Memory persists the
`ResearchSpec` and the set of `VerifiedRecord`s. A scheduled `research_run` re-acquires, diffs
against stored records, and reports only what is new or changed, so repeat runs get cheaper and the
shortlist improves over time instead of restarting from zero.

## 13. Phased roadmap (each phase ships on a branch with verification evidence)

- Phase 1 DONE: data model (`research/models.py`) plus the deterministic grounding guard
  (`research/grounding.py`), with a full offline test suite (`tests/test_research_grounding.py`,
  20 tests). No model and no network needed to test. This is the invariant that makes invented
  output impossible.
- Phase 2 DONE: Spec Compiler / self-prompting (`research/spec.py`) and Planner
  (`research/planner.py`), stub-safe with a deterministic fallback. Budget numbers are parsed in
  code and never trusted to a model. Tests: `tests/test_research_spec.py`, 12 tests.
- Phase 3 DONE (offline core): structured extraction (`research/extract.py`), the CRAG-style
  verdict/sufficiency layer (`research/verify.py`), and the pipeline orchestrator
  (`research/pipeline.py`) with the bounded corrective re-acquisition loop. Acquisition I/O is
  injected so the whole pipeline runs and is tested end to end offline. Tests:
  `tests/test_research_pipeline.py`, 9 tests. The end-to-end test proves a real listing verifies,
  a thin page lands in could-not-verify, and a model-claimed gym with no source quote is forced to
  Unknown.
- Phase 4 DONE: real acquisition adapters (`research/acquire.py`) bind the pipeline to the
  SearXNG `SearchExecutor` and the browser-worker extractor (reusing the ledger's injected
  clients); `research_run` action type (auto, public-only) with a policy test per decision, an
  executor branch, and the `/v1/research/run` route in both proxy configs. `account_create`
  remains human-approved `step_up`; no CAPTCHA handling, by policy.
- Phase 5 (Hermes) DONE: Telegram now has `/org research <topic>` and the `agentorg_research`
  tool, both routed to `/v1/research/run` with an extended timeout, formatting only verified,
  quoted results plus the explicit could-not-verify list. The Control Room panel remains open
  work, as does retiring the free-form supervisor path for research-shaped questions.
- Phase 6: prompt-optimization pass in the `model_eval` harness (including a grounding-rate
  golden suite, currently missing from `model_eval_suites.py`), the scheduled incremental
  research task with persisted specs and run-over-run diffing, and the Tier-2 embedding +
  reranker entailment layer once measured on the real machine.

## 13.1 Adversarial audit hardening (2026-06-10)

A multi-agent adversarial audit (7 dimensions, findings independently re-verified against the
code) confirmed and fixed the following in one hardening round, each locked in by a regression
test in `tests/test_research_audit_fixes.py`:

- Quote laundering (critical): a fabricated numeric value paired with any real-but-unrelated
  page quote passed the guard. Fixed with `value_consistent_with_quote`: every digit group in a
  value must appear in its quote; digitless values defer to chain-of-verification.
- Chain-of-verification was designed but unbuilt. Implemented as a bounded, fail-open,
  schema-constrained model pass (`verify.chain_of_verification`) that re-checks each quoted
  claim against its own quote and downgrades refuted claims; the pipeline re-guards after it.
- Multi-record pages collapsed to one Frankenstein record. The extractor now returns one record
  per distinct result (bounded array schema), and numeric consistency kills cross-listing
  field mixes.
- Freshness was dead on the live path (`source_date` hardcoded empty; future dates scored
  fresh). `extract_source_date` parses labeled and ISO dates from page text; future-dated
  sources score `unknown`, never fresh.
- `parse_budget` turned bare years and sqft numbers into budget caps. Amounts now require a
  dollar sign or budget context, and year-like bare numbers are excluded.
- Self-consistency shipped disabled (k=1) and kept the first sample's quote blindly. Default is
  now k=3 (quality over speed, per the owner's mandate), an even split rejects the field, and
  the quote that actually verifies against the page wins.
- `strip_unevidenced_urls` was implemented but never called. `report_payload` now strips any
  URL outside the run's provenance from all free text.
- `source_blocklist` was dead; the pipeline now filters blocked hosts at acquisition.
- Duplicate field claims could inflate `support_score` and silently last-write-win; claims are
  deduped first-wins with a `conflicting_claims` flag.
- Unicode and punycode hosts now normalize to one identity (IDNA) so evidence matching cannot
  miss across the search-provider/browser-worker boundary.
- Spec enrichment is schema-constrained and routed to the resident workhorse model, keeping a
  research run single-model on the 8 GB card; the corrective loop now generates field-targeted
  queries from the still-unverified required fields instead of only broadening.
- Telegram fix (critical): `/org research` and `agentorg_research` did not exist, so rental
  queries still hit the free-form path that fabricated listings. Built in Phase 5 above.

Known-open, deliberately not claimed as done: the Control Room research panel, retiring the
free-form path for research-shaped questions, the grounding-rate eval suite, incremental
memory, and the measured Tier-2 entailment layer (all Phase 6 scope).

The complete continuation contract for this slice, including the full audit ledger (every
confirmed finding, its fix, and its locking test) and every remaining work item with exact
files, implementation sketches, and acceptance criteria, lives in
`docs/phase2y-continuation.md`. Any agent continuing this work should read that file and pick
the next OPEN item in priority order.

## 14. What changes for the user

After Phase 5, a rental request through Telegram routes to `research_run`. The reply contains only
listings whose address and link were actually fetched, each field marked `Unknown` where the source
did not state it, each record dated and freshness-checked, plus an explicit "could not verify" list
and the next search plan. Fewer rows, all real. That is the trade the user asked for: quality and
verified accuracy over fast and fabricated.
