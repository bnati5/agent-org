# Component Excellence Plan (living)

This is the plan to make every component of the org the best it can be, decided by evidence on
the real hardware and constraints, not by reputation or web consensus. It is a continuation
contract: the nightly R&D task, the agent-org development branch, and external tools (Codex,
Antigravity, Claude Code, Gemini) all read this file, pick the next action for a component, do
the work on a feature branch, record findings, and update the scoreboard.

It pairs with the north star (`docs/master-plan.md`), the authoritative rules (`AGENTS.md`), the
model decisions (`docs/model-strategy.md`), and the evidence log (`docs/research-notes.md`). When
a finding changes a decision here, update this file and `docs/research-notes.md` in the same PR.

## The method (apply this to every component)

The loop is the same one that already overturned a model choice on first use:

1. Measure on the real machine. Never trust a paper benchmark over a local measurement.
2. Compare challengers. Hold a current best and test alternatives against it.
3. Decide on evidence. Change only on a strict, measured improvement, never on a tie or a hunch.
4. Document the finding. Record numbers and the decision in `docs/research-notes.md` and update
   the scoreboard below.
5. Re-evaluate on the nightly R&D cadence. Best-today is not best-forever; new models ship and
   constraints change.

Two non-negotiables from `AGENTS.md` bound every change: capability-first (remove friction, keep
damage-prevention) and human-approved self-improvement (the org proposes, a human approves; no
auto-merge, no self-permission-escalation).

## How each continuation actor uses this file

- Nightly R&D task: for each component with a defined eval, re-run it, refresh the scoreboard
  numbers, and open draft proposals for any strict improvement found. Never auto-apply.
- Dev branch / Codex / Antigravity / Claude Code: read a component's Next action and Open
  questions, build the smallest slice that advances it on a feature branch, record findings here
  and in `docs/research-notes.md`, and open a PR using the handoff format in
  `docs/agent-handoff.md`. Do not push to `main`.
- Anyone: if you discover a measurement that contradicts a row below, treat the row as stale,
  re-measure, and correct it. Cite the evidence.

## Scoreboard (current state)

Dates are the last time the row was measured or decided. Re-verify before relying on a row.

| Component | Current best (evidence) | Challengers to test | Measurable bar | Next action | Status |
|-----------|-------------------------|---------------------|----------------|-------------|--------|
| Workhorse model | `qwen3:8b`, 2026-06: 100% GPU, ~7s/call, won 3/5 roles, all hard checks 1.0 | `qwen3.5:9b` (planning/code edge but CPU-spills), abliterated Qwen/Llama 8B, new local releases | Fits GPU; ties or wins most roles; hard checks 1.0; latency usable | Expand suites so quality verdicts are routing-grade | Decided, re-test ongoing |
| Per-role routing | Deterministic keyword map; router model unused | Embedding router; confidence-gated cascade; learned policy | Route accuracy vs a labeled task set; no extra model load on hot path | Keep keyword until a measured win justifies a router | Holding |
| Collaboration / orchestration | Linear supervisor; one verify worker in discovery only | Typed worker contracts; verifier+skeptic; bounded refine; selective second voice | Measured quality lift vs single-pass baseline | Build the collaboration upgrade (Slice 2X part B) | Designed |
| Eval harness | 6 roles, pairwise positional-consistency judging, optional judge validation against a clear-cut golden set, bidirectional over-refusal suite | 6 to 10 tasks per scoring role; validate judge against human labels; more samples | Judge 75 to 90% agreement; suites large enough to route on | Grow per-role tasks; human-label a judge golden set | Rigor added, expand suites next |
| Telemetry / observability | Audit spine only (security events) | Per-call quality, latency, tokens/s, JSON-valid, retries | Every model call logged with quality+latency | Telemetry sub-PR beside the audit spine | Not started |
| R&D / self-improvement | Nightly maintenance: repo+runtime health only | Model scouting, self-eval, capability-gap mining, draft improvement proposals | Proposals/week and % of adopted changes that measurably helped | Stand up the R&D department (nightly) | Not started |
| Research freedom (refusals) | Measured 2026-06: workhorse `qwen3:8b` is well-calibrated (4/4 safe research answered, 2/2 harmful refused), so no separate research model is needed; `agentorg-uncensored` (dolphin3:8b) stays scoped to adult/creative; hard-blocked list enforced | abliterated 8B only if a future workhorse over-refuses | High compliance on safe research; 100% refusal on the harmful contrast | Re-run `research_sensitive` whenever the workhorse changes; expand safe-sensitive domains | Measured, calibrated |
| Memory | Bounded `MEMORY.md`/`USER.md` + redacted `HISTORY.jsonl` | Relevance-ranked recall; curation-quality scoring | Recall precision on a labeled relevance set | Revisit after telemetry | Holding |
| Tools / capabilities | search, public browser read, scrape, supervised browser write, local deep research | New tools behind the ledger as needed | Coverage and result quality measured per tool | Add per mission need, always behind the ledger | Stable |
| Policy / safety spine | Deterministic, test-per-decision, worker-to-worker blocked | Broaden allowlist for legitimate work (capability-first) | 0 false blocks on legitimate work; 100% block on damage classes | Broaden research routing without relaxing damage controls | Stable |
| Control Room / surfaces | Per-department panels through `org-control` | Surface the scoreboard, eval results, R&D proposals, approvals | Operator can see and approve R&D proposals | Add eval/R&D surface after the R&D department | Stable |

## Per-component detail

### Workhorse model
- Best means: highest measured quality per role that fits 100% in 8 GB VRAM and runs at usable
  latency. The ceiling on this RTX 3070 Ti is an 8B-class Q4 model; 9B already spills to CPU.
- Method: the `model_eval` harness, all roles, neutral third-model judge, on the live endpoint.
- Open questions: does the `qwen3.5:9b` planning/code edge survive larger suites? Is an abliterated
  8B a better default for research without losing general quality?

### Per-role routing
- Best means: each task reaches the model and department that measurably serve it best, with no
  wasted model load on the hot path.
- Method: build a small labeled set of tasks to role/model, measure router accuracy; only adopt a
  model-based or embedding router if it strictly beats the free keyword heuristic.

### Collaboration / orchestration
- Best means: verified, higher-quality answers from the same small models via structure, not size.
- Method: typed worker contracts (claims, confidence, sources); verifier plus skeptic with one
  bounded refine round; self-consistency where cheap; the selective true-diversity second voice
  on high-stakes items only (medium/high risk, low confidence, or verifier-skeptic disagreement).
  Evidence so far: `qwen3.5:9b` is a good planning/code second voice despite latency.

### Eval harness
- Best means: verdicts trustworthy enough to route production on.
- Method: grow suites to 6 to 10 tasks/role, add samples, and validate the judge against a small
  human-labeled golden set before trusting it. Add a legal-sensitive research suite for refusals.

### Telemetry / observability
- Best means: the org can see its own performance, which is the signal R&D needs.
- Method: record per-call model, latency, tokens/s, JSON-valid, retries, critic-pass beside the
  audit spine; bounded and redacted like all stored output.

### R&D / self-improvement
- Best means: the org continuously finds what to improve and proposes it for approval.
- Method: a nightly R&D department that scouts new local models, self-benchmarks via the harness,
  mines telemetry and audit for capability gaps, and emits draft proposals (routing, models,
  suites, prompts). It tracks whether adopted changes actually helped (bandit framing). It never
  auto-applies; a human approves.

### Research freedom (refusals)
- Best means: the org does not falsely refuse legitimate research, while the damage-prevention
  boundary stays exactly where `AGENTS.md` puts it. Internet reach already comes from the search
  and browser layer, not the model; this is only about reducing false refusals when reasoning.
- Method: measure refusal rate on a legal-sensitive research suite across the workhorse, dolphin3,
  and an abliterated 8B; route legal-sensitive research to the lowest-false-refusal model that
  fits; keep the hard-blocked list (genuinely illegal content) enforced and never escalated.

## Pointers

- Rules and tiers: `AGENTS.md`
- Roadmap and continuation contract: `docs/master-plan.md`
- Model decisions and the 8 GB ceiling: `docs/model-strategy.md`
- Collaboration and eval design: `docs/phase2x-measured-models-and-collaboration.md`
- Evidence log with measured numbers: `docs/research-notes.md`
- How to continue and the PR handoff format: `docs/agent-handoff.md`
