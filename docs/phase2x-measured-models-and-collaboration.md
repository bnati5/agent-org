# Slice 2X: Measured Model Selection and Collaboration Upgrade

This slice makes two things rigorous: which local model does each job, and how the agents
critique each other before an answer is trusted. Both are grounded in the evidence recorded in
`docs/research-notes.md` (section "Slice 2X measurement substrate and quality-first model
strategy source refresh") and in `docs/model-strategy.md`.

The guiding constraint is the user direction: optimize for accuracy, quality, and intelligence,
not speed, within an 8 GB VRAM budget. The user can wait.

## Part A: the eval harness (model_eval action)

A typed, internal-only, read-only `model_eval` action behind `org-control`. It runs candidate
models through role-specific golden task suites and produces a ranked leaderboard plus routing
proposals. It performs no external writes, so it auto-approves like `maintenance_report` and
`opportunity_scan`.

Method, chosen from the 2026 evidence:

- **Hard programmatic checks first.** Deterministic, bias-free signal: JSON-valid rate, required
  keys present, non-refusal, output within length bounds, latency, output size. These anchor the
  eval to checkable facts before any opinion is involved.
- **Pairwise relative judging, not absolute scores.** For each task, a local judge model compares
  two candidates' answers and picks the better one, with option order randomized to fight
  positional bias. Absolute "score this 1 to 10" is avoided because it suffers positional,
  verbosity, and style biases and does not calibrate across runs.
- **Quality-weighted composite.** Ranking weights pairwise win rate first, hard-check pass rate
  second, and latency only as a minor tiebreak, because the user wants quality over speed. A
  model swap or CPU offload is acceptable when the eval proves a quality gain.
- **Routing proposals, never auto-applied.** When the winning model for a role differs from the
  configured model, the harness emits a proposal with a rationale. Applying it is a separate
  human-approved step (see Part C). No routing change is ever an unreviewed automatic action.

Golden suites are small and role-scoped (research, planning, code, json_scoring, synthesis) so a
real run is feasible on the workstation. They live in code so they are versioned and auditable.

Validation discipline: before a local judge is trusted, it is checked against a small
human-labeled golden set (target 75 to 90 percent agreement). Until then the harness reports the
judge's agreement caveat alongside results.

## Part B: collaboration upgrade (verifier, skeptic, selective true-diversity)

The generic supervisor path today merges worker free text with no critique. The upgrade adds
structured, adversarial verification, sized for a single-GPU box.

- **Typed worker contracts (blackboard).** Workers return structured claims with confidence and
  sources instead of prose, so synthesis and verification stop losing information.
- **Verifier plus Skeptic, asymmetric roles.** One role confirms; the other is explicitly told to
  attack the answer and assume it is wrong. Asymmetry beats symmetric same-model debate, which on
  one resident model is an echo chamber prone to the documented conformity and problem-drift
  failure modes.
- **Bounded refine.** At most one to two critique-and-revise rounds, then a hard stop, because the
  evidence shows most gain is in the first critique and extra rounds invite drift.
- **Self-consistency where cheap.** For scoring and ranking, sample the workhorse a few times and
  take the majority. This rivals debate without the conformity trap and fits one model.
- **Selective true-diversity second voice.** Debate only helps when the minds are genuinely
  different. On one resident model that diversity is absent, so for high-stakes items (high impact,
  low confidence, or a failed verifier check) the critic stage may pull in a genuinely different
  model as an independent second voice: an on-disk model such as `qwen3:8b` or `qwen2.5:7b`, or a
  CPU-offloaded larger model such as `qwen3.5:27b`. This recovers real debate diversity on the few
  cases worth the model swap, instead of paying for it on every request. Which model and when is a
  measured decision the eval harness informs, not a blanket setting.

High-stakes is defined explicitly (not vibes): an item qualifies when its action risk is medium or
high, when the worker's self-reported confidence is below a configured floor, or when the verifier
and skeptic disagree. Only then is the second-voice model swap spent.

## Part C: telemetry and the nightly loop

- **Per-call telemetry** beside the audit spine records model, latency, tokens per second where
  available, JSON validity, retry count, and critic-pass rate. This is the online signal.
- **Nightly maintenance runs the eval** (the user's proposal). The nightly pass re-runs the harness
  on the current candidates, writes a `model_eval` action, and surfaces routing proposals as draft
  proposals under the existing approval spine. Offline eval sets the prior leaderboard; online
  telemetry refines it; a human approves any routing change. This is the contextual-bandit framing
  made safe: explore challengers, exploit the proven best, never self-escalate without review.

## Build order (sub-PRs)

1. Eval harness: `model_eval` action, engine, golden suites, `/v1/models/evaluate`, tests. (this PR)
2. Per-call quality and latency telemetry beside the audit spine.
3. Nightly-maintenance eval pass that emits routing proposals as draft proposals.
4. Collaboration upgrade: typed worker contracts plus verifier and skeptic critic with bounded
   refine and the selective true-diversity second voice.

Each sub-PR ships on a feature branch with offline stub-mode tests and a PR handoff note. No
routing or model change is ever applied without human approval.
