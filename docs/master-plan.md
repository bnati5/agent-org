# Agent Org Master Plan

This is the north star. Any agent (or the system itself) should read this, pick the next
unstarted slice, build it on a feature branch, and open a PR with verification evidence.
It is intentionally durable so work continues across sessions without context loss.

## Mission

A fully local, free (local-LLM) agent organization that helps with day-to-day life and
research, expands and repairs itself, and autonomously finds and pursues ways to make money
(side hustles, content, e-commerce, trading, opportunity-seeking). It should behave like a
company of specialized local agents, each on a model suited to its task, steered from one
simple chat box with everything else behind the UI.

## Operating principle: capability-first, not blocker-first

Remove friction, keep damage-prevention. This matches the user's own words: the agent should
do whatever it asks of it, as long as it does not create legal trouble or leak information an
attacker could use to drain accounts. Those two sentences are the damage-prevention layer we
keep. Everything that is mere friction (per-click approvals on benign reads, blanket tool
bans, over-low caps, stale phase prose) is removed.

Non-negotiable damage-prevention controls (cost nothing in capability):

- No secret leakage. Redact secrets in audit, actions, memory, and the chat boundary.
- No illegal activity, fraud, spam, CAPTCHA or ban evasion, malware, or credential theft.
- No moving money, purchases, public posts, account creation tied to identity or payment, or
  messages to real people without the human-approval token (`step_up`).
- Browser egress stays public-only (block localhost, private, link-local, reserved, and
  cloud-metadata targets). Tokens never enter an isolated worker. Workers never talk to each
  other; they submit only to their supervisor.

See `AGENTS.md` for the authoritative action tiers (`auto`, `supervised`, `step_up`, `blocked`).

## Org shape

```
        Control Room (chat) / Telegram  ->  org-control (policy, audit, ledger, memory)
                                              |
                                  Executive supervisor (LangGraph)
                                              |  fan-out (bounded thread pool)
   +--------------+--------------+--------------+--------------+
 Opportunity    Daily-life     Tool-scout      Maintenance     (future departments)
   Scout        assistant     + security lab    (nightly)
 scout/scrape/                 quarantine +     audit+test+
 triage/verify/                scan + patch     fix-PR
 report
```

Departments share one action ledger, one audit spine, one memory, and one model-routing
table. Every capability is an action type behind the ledger, never a free-form chat power.

## Ordered roadmap

1. DONE Slice 2A: Opportunity Scout department + parallel execution spine, plus structured,
   ranked, actionable candidates (score, time-to-test, cost, legality, risk, evidence,
   sources, next actions). See `docs/phase2a-opportunity-department.md`.
2. DONE Slice 2A.2 (library-first): scan-gated adoption of
   `langchain-ai/local-deep-researcher` at commit `e1721099870bb6169a8b30d11a43e1dd7a7853ab`
   blocked the upstream locked dependency set, then retried with a worker-owned patched
   dependency lock that passed pip-audit and Trivy. The internal-only worker now sits behind
   `POST /v1/opportunities/scan`, uses internal SearXNG, sets `FETCH_FULL_PAGE=false`, receives
   no secrets, publishes no host ports, and maps cited reports into the existing
   `OpportunityCandidate` schema. See `docs/phase2a2-local-deep-researcher.md`.
3. DONE Slice 2B: Daily-life assistant department for pasted text and public URLs. It adds
   a draft-only `daily_assist` action, `POST /v1/daily/assist`, a Control Room panel, and
   Hermes `/org assist`, without Gmail, Calendar, OAuth, or sending. See
   `docs/phase2b-daily-life-assistant.md`.
4. DONE Slice 2C: Nightly maintenance + self-improvement / skill-writer. Local Windows
   maintenance inspects runtime actions and GitHub Actions runs repo audits. It stores bounded
   `maintenance_report` actions, opens issues for findings, drafts skill proposals under
   ignored runtime, and never auto-merges. See `docs/phase2c-nightly-maintenance.md`.
5. DONE Slice 2D: Supervised browser workflows. It adds ledger-backed `browser_workflow`
   proposals, one-context bounded browser steps, Control Room workflow building, and Hermes
   `/org workflow` plus `/org execute`. Persistent profiles and unattended account templates
   are intentionally deferred. See `docs/phase2d-browser-workflows.md`.
6. DONE Slice 2X: Measured model selection and collaboration upgrade. Make model choice a
   science instead of a static guess. Add a role-based eval harness (pairwise relative judging
   plus hard checks such as JSON-valid rate, format adherence, refusal rate, latency) as a typed
   `model_eval` action, per-call quality and latency telemetry beside the audit spine, and a
   nightly-maintenance evaluation pass that proposes routing-table changes as draft proposals
   under the existing approval spine. Upgrade collaboration on the generic supervisor path with
   typed worker contracts (a blackboard case file) and a verifier-plus-skeptic critic pass with
   one bounded refine loop. The model set is chosen by measurement: the harness showed the
   paper-best `qwen3.5:9b` spills to CPU on the 8 GB card, so `qwen3:8b` is the resident workhorse
   and `qwen3.5:9b` is the eval challenger. See `docs/model-strategy.md`. Rationale: you cannot
   pick the best model for a capability you cannot measure, so this substrate comes before the
   high-risk 2E lab. The per-component plan and continuation contract for making every part of the
   org the best it can be lives in `docs/component-excellence.md`; the nightly R&D task and
   external tools follow it.
7. IN PROGRESS Slice 2Y: Grounded deep research department. Verification-first research where
   every fact binds to a fetched source and a verbatim quote, unverifiable fields come back
   Unknown, and freshness is first-class. Built after a Telegram run fabricated rental listings.
   Core, action type, route, Telegram `/org research`, and a full adversarial-audit hardening
   round are done (302 tests). Design: `docs/phase2y-grounded-deep-research.md`. Remaining work
   with exact implementation instructions and acceptance criteria:
   `docs/phase2y-continuation.md` (the Slice 2Y continuation contract; any agent should pick the
   next OPEN item there).
8. Slice 2E: OSS tool scout and sandboxed security lab. Discover public repos, shallow-clone
   into ignored quarantine, run read-only scanners in a network-isolated hardened worker, gate
   a developer patch at `step_up`. Scan-only first, patch-and-promote second. Never execute
   cloned code in `org-control`. Roadmap-flagged high risk; do not rush.
9. Slice 2F: Money-execution rails. Content drafting and e-commerce research run auto;
   paper-trading is allowed; real money movement stays `step_up`.
10. Phase 3: The autonomous organization. Evolve from a handful of departments into a large,
    multi-department org that acts on the owner's behalf with maximum standing autonomy, fenced
    by a deterministic security architecture rather than a more-trusted model. It adds standing
    pre-approvals with budgets and allowlists, auto-promotion of proven workflows, an async job
    spine and durable store, a department registry with typed contracts and verifier passes,
    namespaced taint-carrying memory, per-worker egress allowlists with an injection canary
    harness, a credential and session vault, a standing-goal scheduler, an optional tool-denied
    OpenClaw channel gateway, and eval-gated self-improvement. The capability-first reconciliation:
    the only guardrails kept are the deterministic choke points that defeat an injected attacker
    (a malicious page or message is the hacker), and all other friction is removed. The full
    design, autonomy charter, and ordered slices (build 3B first) live in
    `docs/phase3-autonomous-org.md`. This is direction-setting from the owner; build it after the
    open 2-series slices unless the owner reprioritizes.

## How to add a department (the repeatable pattern)

Slice 2A established the pattern every later department reuses:

1. Add specialized workers in `graph/agents.py` (a `build_<dept>_workers` builder), each with a
   focused system prompt and a routed model (cheap model for broad work, reason model for
   scoring and synthesis).
2. Add a runner in `graph/` that orchestrates the workers and fans independent per-item work out
   through `graph/pool.run_parallel` (bounded by a settings cap). The runner is the only
   orchestrator; workers submit results back, never to each other.
3. Add the action type to `policies.py` (proposal and execution) with a test per decision, and
   an executor branch in `actions.py` that persists a bounded, redacted result.
4. Expose it through `org-control` in `api/routes.py`, and add the matching `/api/...` route to
   BOTH `apps/control-room/nginx.conf` and `apps/control-room/vite.config.ts` (the proxy
   allowlist plus rewrite live in both; a new endpoint reached from the UI must be added to
   both or it 404s).
5. Surface it in the Control Room reusing existing panel patterns, with motion tied to activity.
6. Ship on a feature branch with tests and a PR handoff note. Do not push to `main`.

## Verify before pushing

- `uv run --directory services/org-control --extra dev pytest`
- `scripts/verify.ps1` when Docker is available
- `scripts/run-maintenance.ps1 -Mode Local -NoDockerSmoke`
- Control Room: `npm --prefix apps/control-room run build`, then browser QA at
  `http://127.0.0.1:3000`
