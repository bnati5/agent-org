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
2. BLOCKED Slice 2A.2 (library-first): scan-gated adoption of
   `langchain-ai/local-deep-researcher` at commit `e1721099870bb6169a8b30d11a43e1dd7a7853ab`
   found HIGH dependency findings in the upstream locked dependency set. Do not wire that
   lockfile into the control plane. See `docs/phase2a2-local-deep-researcher.md`.
3. NEXT Slice 2A.2b: retry `local-deep-researcher` adoption with the same source commit but a
   worker-owned patched dependency lock. Force patched versions for the vulnerable packages,
   rescan the exact resolved worker environment, then add the internal-only worker if the scan
   gate is clean. The worker must use internal SearXNG, set `FETCH_FULL_PAGE=false`, receive no
   secrets, publish no host ports, and map cited reports into the existing
   `OpportunityCandidate` schema.
4. NEXT Slice 2B: Daily-life assistant department (research, summarize, draft replies). Reuse
   the discovery spine: specialized workers behind a new department route and action type.
5. Slice 2C: Nightly maintenance + self-improvement / skill-writer. A scheduled job that runs
   dependency and test audits and opens fix-PRs. It proposes, it never auto-merges.
6. Slice 2D: Account-creation and multi-step human-like browser workflows. Supervised single
   sessions promoted to unattended only after several clean approved runs.
7. Slice 2E: OSS tool scout and sandboxed security lab. Discover public repos, shallow-clone
   into ignored quarantine, run read-only scanners in a network-isolated hardened worker, gate
   a developer patch at `step_up`. Scan-only first, patch-and-promote second. Never execute
   cloned code in `org-control`. Roadmap-flagged high risk; do not rush.
8. Slice 2F: Money-execution rails. Content drafting and e-commerce research run auto;
   paper-trading is allowed; real money movement stays `step_up`.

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
- Control Room: `npm --prefix apps/control-room run build`, then browser QA at
  `http://127.0.0.1:3000`
