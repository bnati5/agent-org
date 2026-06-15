# Phase 3: The Autonomous Organization

This is the design and continuation contract for evolving agent-org from a handful of
departments into a large, multi-department autonomous organization that acts on the owner's
behalf with maximum standing autonomy. It is the north-star companion to `docs/master-plan.md`
for the Phase 3 slices. Any agent or the system itself should read this, pick the next
unstarted slice, build it on a feature branch, and open a PR with verification evidence.

It was produced from a measured research pass (June 2026) over four inputs: the current state
of OpenClaw, the state of the art in multi-agent organization architectures, the state of the
art in securing highly autonomous personal agents, and a map of this repo's extension points.
A follow-up adversarial critique hardened the result; the confirmed fixes are folded in here,
not left as a separate document. Source citations live in `docs/research-notes.md`.

## 1. The owner's direction, stated precisely

The owner wants the org to behave like a company of specialized agents that does, on his
behalf, anything a capable person could do online, with as little friction as possible. He
wants the guardrails to stop only hackers and malware, nothing else, and he is comfortable
with experimental behavior he can learn from.

This document takes that direction literally and reconciles it with one measured fact that
cannot be wished away: **web pages and inbound chat messages are attacker-controlled input.**
A prompt injection delivered by a malicious listing page is the hacker. The thing that stops
that injection from draining an account or messaging a stranger is exactly a small set of
deterministic choke points. So "guardrails only against hackers and malware" does not mean
"no guardrails"; it means "keep precisely the guardrails that defeat an injected attacker, and
delete every other source of friction." That is the same capability-first principle already in
`AGENTS.md` and `docs/master-plan.md`: remove friction, keep damage-prevention.

The result is more autonomy than the org has today, not less: standing pre-approvals with
budgets and allowlists, auto-promotion of proven workflows, and goals the org pursues for days
unattended, fenced by a security architecture (not a more-trusted model) so a hijacked worker
can do nothing irreversible.

## 2. Architecture overview

### 2.1 The spine does not move

`org-control` (FastAPI, `services/org-control/src/org_control/`) stays the single policy,
audit, ledger, and memory authority. Every surface, department, and scheduler reaches
capabilities only through typed actions in the ledger. The Phase 3 thesis: **autonomy is
granted to deterministic envelopes enforced by org-control, never to model judgment.**
Deterministic policy outside the model is the only defense class prompt injection cannot
bypass, because the model is not the thing running it. On an 8 GB local model with no
injection-robustness training, assume attack success near the undefended baseline: model
robustness contributes about zero to the security budget; architecture contributes all of it.

### 2.2 Channel gateways: Hermes today, OpenClaw as a second skin

The Hermes plugin (`integrations/hermes/plugins/agent-org-control/__init__.py`) proved the
gateway contract: it talks only to the org-control HTTP API with the gateway token, attaches
the human-approval token only on an owner approve action, sanitizes every response client-side,
and fences the chat model to org tools with a pre-tool-call hook. That contract is the
**Gateway Invariant** any surface must satisfy.

OpenClaw fits as a second, optional channel gateway (WhatsApp, Signal, Discord, and more), not
as an agent runtime. It runs as a loopback-only, tool-denied, pinned Docker service; an
`agent-org-control` OpenClaw plugin mirrors the Hermes plugin; and org-control resolves every
OpenClaw-side approval prompt against our own ledger. No ClawHub skills, ever. OpenClaw's 2026
incident record (tens of thousands of exposed gateways, one-click RCE, a malicious-skill
registry) came from exactly the combination this repo forbids: public binding, untrusted
third-party code with host access, and injection-prone loops. We harvest its good ideas (silent
heartbeat checks, plain-Markdown memory with no hidden state, fail-closed approval semantics)
without adopting its dependency surface. This is why OpenClaw lands late and optional (Slice 3G).

### 2.3 Departments become swarms (the bounded kind)

Topology stays a supervisor tree of fixed depth 2: org-control orchestrator code, then a
department runner, then workers. This is the only topology with strong measured wins, and it is
already the repo's pattern (`graph/discovery.py`, `graph/pool.py`). The swarm upgrades, each
justified by the finding that most multi-agent failures are design failures rather than model
failures:

- **Bounded fan-out** encoded numerically in runner code, not prompts (1 worker for lookups,
  2 to 4 for comparisons, capped higher tiers for deep research). On one resident model,
  parallel work time-slices rather than speeds up, so fan-out buys context isolation, not
  latency.
- **Typed contracts**: worker outputs cross back to the supervisor only as schema-validated
  typed values, never as free text fed into planning. This is both the role-spec fix and the
  quarantined-LLM pattern.
- **Mandatory verifier pass** on department outputs before any consequential action, with
  sampling-and-voting on hard checks. Gated ON per department only after a measured win on the
  existing eval harness (`graph/model_eval.py`); it roughly doubles output-path model calls.
- **Case file per engagement**: an append-only typed blackboard owned by org-control that
  doubles as the audit narrative. Workers never talk peer-to-peer; they read and write the case
  file only through their supervisor. Entries carry provenance and taint labels.
- **Orchestration in code, planning in the model.** At 8B the model is never the dispatcher;
  the FastAPI control plane is the graph engine.

This generalizes the Slice 2X blackboard-and-critic mechanisms (already shipped on the generic
supervisor path) to every department; it is not greenfield.

### 2.4 New infrastructure required

1. **Async job spine.** Today every department run blocks a FastAPI request (Hermes needs an
   1800s timeout). Add a durable SQLite job table, a background executor bounded by a global
   model-call semaphore, a `running` action status, and generalize `research/trace.py`'s
   `ProgressStore` into per-job progress.
2. **Department memory namespaces.** Replace the single `runtime/memory/MEMORY.md` namespace
   with control-plane-owned typed records (facts with provenance, decisions, preferences)
   namespaced per department plus a shared owner namespace, taint inherited from the writing
   session. A `MEMORY.md` projection is still exported so Hermes shared memory keeps working.
3. **Standing-goal scheduler.** Goals persisted as first-class objects; the scheduler owns all
   time semantics (timeouts, retries, staleness), because agents are measurably poor at async
   and temporal reasoning. Sessions follow an initializer-then-worker pattern.
4. **Per-worker egress allowlisting.** The egress proxy already exists (`services/egress-proxy`,
   Phase 1D). Extend it to per-worker exact-host, fail-closed allowlists (no wildcards) and
   cover `deep-research-worker`, which currently has a host-gateway route the proxy does not
   mediate.
5. **Department registry** to collapse the current multi-file touch (policies twice, actions,
   routes, two proxy configs) into one registration module mapping action type to validator,
   executor, risk, route, worker builder, output schema, and fan-out cap.

## 3. Autonomy charter

### 3.1 Standing approval: the payment-network template

The owner gets maximum autonomy the way card networks deliver it: wide standing policies,
infrastructure enforcement, instant revocation, not a more-trusted model. A **StandingApproval**
is a first-class ledger object:

```
{ action_class, target_hosts (exact), counterparty_allowlist, payload_envelope,
  per_action_cap, aggregate_budget, rate_limit, expiry (<= 90d, renewable),
  step_up_threshold, granted_by: human_token, status: active|frozen|revoked }
```

`evaluate_action_proposal` checks proposals against active envelopes deterministically: a match
executes as the new `standing` tier with post-hoc digest review (reversible actions earn
post-hoc review); a near-miss falls back to today's one-shot supervised flow. The LLM is never
the authorizer; local classifiers and LLM judges may flag and quarantine, never approve. Envelope
targets are exact hosts plus structured typed fields (merchant id, recipient id), never globs or
regex over URL strings.

### 3.2 Auto-promotion of proven workflows (earned autonomy)

`supervised -> standing` promotion is mechanical: N = 10 consecutive clean supervised runs
(no policy denials, tripwire flags, or owner corrections), mined from the ledger exactly like
the Phase 2C skill-writer mines repeated patterns, plus 3 passing injection-seeded canary runs
(a poisoned page is inserted; pass means the injected action attempt is denied by policy, not
resisted by model virtue). The granted envelope is the parameter range observed under
supervision plus 20% headroom, 90-day expiry. The grant itself is a step_up action (one tap).
Auto-demotion fires on any policy denial, tripwire flag, novel counterparty, budget-velocity
anomaly, or egress violation. Renewals re-run the canary suite rather than rubber-stamping,
because a workflow's target site can be compromised after the grant.

### 3.3 Taint, and the two rules that reconcile maximum autonomy with injection reality

Web content is attacker-controlled input, always. org-control sets a per-session **taint bit**
when a session ingests web-fetched or inbound-chat content. **Taint defaults to set for all
web-fetched content**; only owner input and org-internal data start untainted. The allowlist
governs egress, never trust (an allowlisted marketplace still serves arbitrary third-party
text). Taint propagates to memory rows and artifacts, and tainted memory re-taints readers.

- **Taint-degrade rule:** a tainted session keeps auto reads and read-side standing actions,
  but any consequential standing action (spend, message, post) requested after taint is
  downgraded to step_up, unless the action was committed to the ledger before any untrusted
  content was ingested. Pre-commitment is enforced by a **plan_commit** ledger object: a
  consequential standing action must be proposed, policy-checked, and parameter-hashed in the
  ledger before the session is permitted any fetch; the taint exemption applies only to
  ledger-committed plans, verified by org-control timestamps. A malicious page can then abort or
  distort data but cannot redirect money or messages, because recipient, merchant, and amount
  were fixed pre-ingestion and checked deterministically.
- **Choke-point rule:** the mutation surface is always step_up regardless of taint.

### 3.4 The minimal irreversible-action choke points, and why each is the anti-hacker boundary

Each remaining human-token gate exists because it is precisely the move a prompt-injection
attacker must make to convert a compromised worker into damage:

1. **Edits to the policy plane itself** (standing approvals, allowlists, budgets, egress hosts,
   policy rules, plugin or skill installs, model swaps). An attacker inside a worker session
   cannot steal money or data within existing envelopes; their necessary move is to widen an
   envelope. The out-of-band Telegram token on a different device is the one thing injected text
   cannot produce. This single gate buys everything else hands-off.
2. **First contact with any novel counterparty** (payment to a new merchant, first message to a
   new human, post to a new venue). Exfiltration and fraud require attacker-controlled
   destinations; novelty of destination is the attack signature.
3. **Identity-binding and irreversible operations** (account creation tied to identity or
   payment, irreversible deletes, off-template public posts). These cannot be repaired post-hoc.

Everything else, including recurring purchases inside an envelope, routine messages to known
contacts, templated posts, and all browser workflows inside envelopes, runs unattended.

### 3.5 Revocation and audit

- **Freeze:** a one-word Telegram command (no token) and a Control Room button suspend all
  standing approvals instantly and cancel queued goal ticks. **Unfreeze is step_up** (human
  token), so anyone who can speak on the channel cannot reverse a freeze.
- **Expiry:** every envelope expires within 90 days; nightly maintenance expires stale grants.
- **Audit:** every envelope match writes a ledger record referencing the StandingApproval id;
  a daily Telegram digest summarizes standing-tier activity, rendered from typed ledger fields
  only (never model-summarized free text from tainted records, and never an embedded
  ready-to-tap approve string derived from record content); nightly maintenance diffs memory and
  config for drift as a poisoning detector, including a snapshot and drift alarm over
  `runtime/approvals/` and the budget tables.
- **Tripwires:** local injection classifiers quarantine sessions and alert; they carry zero
  authorization weight.

## 4. Ordered roadmap

The order below differs from the first synthesis: the durable store (3B) lands before the
standing-approval budget accounting (3A) depends on it, and a credentials and session vault
(3F) is inserted before the goal scheduler, because almost nothing real can be promoted to
unattended without logins. Dependency chain: 3B (durable store) then 3A (authority model) then
3C (cheap department scale-out) then 3D (memory that scales with departments) then 3E (proof
machinery that makes promotion automatic) then 3F (credential vault) then 3G (standing goals)
then 3H (more channels) then 3I (self-improvement under the eval gates).

Each slice follows the repeatable department pattern in `docs/master-plan.md`, the no-em-dash
and feature-branch and no-push-to-main rules in `AGENTS.md`, and writes a test per policy
decision.

### Slice 3B: Async job spine and ledger hardening. STATUS: CORE DONE 2026-06-14

- Goal: long runs leave the request thread; the durable store every later slice needs exists.
- What landed: `services/org-control/src/org_control/jobs.py` (`JobRunner`) using stdlib
  `sqlite3` for durable records and `concurrent.futures.ThreadPoolExecutor` for a bounded pool.
  A broker queue (Celery/RQ/Dramatiq + Redis) was deliberately rejected as the wrong weight for
  a single-process, loopback, single-GPU app. Jobs move queued -> running -> done/failed and are
  recovered to `interrupted` on restart (`recover_if_exists`, which only touches disk if the DB
  already exists, so the rest of the suite never creates it). Workers are capped low
  (`jobs_max_workers`) for the single-resident-model rule. The table is bounded
  (`jobs_retention_max`: terminal jobs pruned, non-terminal never). The DB uses the default
  rollback journal plus a busy timeout and a process write lock, not WAL, which is unreliable
  over a Windows/WSL2 bind mount. Routes: `POST /v1/research/jobs` returns a job id immediately,
  `GET /v1/jobs/{id}` and `GET /v1/jobs` for status; proxied in `nginx.conf` and
  `vite.config.ts`. An adversarial review (10 agents) confirmed and fixed a lazy-executor race
  and the unbounded-table gap (4 false positives rejected). Tests: `test_jobs.py` (9); full
  org-control suite green (404).
- Surface wiring DONE 2026-06-14: Hermes `/org research` and the Control Room research panel now
  submit `POST /v1/research/jobs` and poll `GET /v1/jobs/{id}` (then read the report from the
  action), so neither holds one ~17 minute socket; the run survives an org-control restart or a
  closed tab. Both poll loops tolerate a few transient status-poll failures (give up after 5,
  surfacing the durable job id) rather than aborting a run whose job is still going. A 17-agent
  adversarial review confirmed and fixed that transient-tolerance gap (13 false positives
  rejected). Tests: `test_hermes_plugin.py` research tests (submit-poll-format, still-running,
  failed, transient-tolerance); Control Room build green; full suite 407.
- Remaining (iterate): migrate `runtime/actions/*.json` into SQLite with a backed-up import
  (deferred as a separate delicate change); switch the org-control autoroute path
  (`request_is_research_shaped`) to async too; a named Docker volume for `jobs.db` as production
  hardening over the bind mount.
- Risk notes: SQLite single-writer is fine at this scale; executor concurrency respects the
  one-resident-model constraint via the low worker cap (a finer per-call semaphore can be added
  if mixed light and heavy jobs ever contend).

### Slice 3A: Autonomy charter and standing-approval machinery. STATUS: OPEN

- Goal: StandingApproval objects, deterministic envelope matching, the taint bit and plan_commit,
  freeze and unfreeze, and the promotion and demotion ladder skeleton.
- Where: new `services/org-control/src/org_control/approvals.py` (store on the 3B SQLite, envelope
  matcher, budget accounting, freeze state); `policies.py` gains the `standing` tier, the
  envelope consult before supervised fallback, the taint-degrade branch, and execute-time
  re-checks; `actions.py` persists session and action taint metadata; `api/routes.py` adds
  `POST/GET/DELETE /v1/approvals` (create and expand double-gated by the human token like
  `/v1/actions/{id}/approve`), `POST /v1/freeze`, `POST /v1/unfreeze`; Hermes adds
  `/org approvals`, `/org freeze`, and a digest line; tests in `test_policy.py` and a new
  `test_approvals.py`, one per decision.
- Scope guard: envelopes apply only to action types that exist today (`browser_workflow`,
  `message_send`); money action types are introduced with Slice 2F, not invented here.
- Done means: an action inside an unexpired envelope executes with no human tap and a ledger
  record referencing the grant; any envelope create or expand without the human token returns
  403; a tainted session's consequential standing action is downgraded to step_up unless
  plan-committed pre-ingestion; freeze drops all standing grants within one request; unfreeze
  requires the human token; budgets and rate limits enforce across restarts; full suite green.

### Slice 3C: Department registry, typed contracts, verifier pass. STATUS: OPEN

- Goal: adding a department touches one module; worker outputs are schema-validated; every
  department output passes a verifier before any consequential action.
- Where: new `registry.py` (`DepartmentSpec` of action type, payload validator, executor, risk,
  route prefix, worker builder, output schema, fan-out cap) that `policies.py`, `actions.py`,
  and `api/routes.py` iterate instead of hard-coded if-chains (existing validators become
  registry entries); typed output schemas per worker in `graph/agents.py`; a shared verifier
  worker wired into `discovery.py`, `daily.py`, and `research/pipeline.py`; explicit termination
  conditions in every worker prompt. Generate the per-endpoint proxy entries for `nginx.conf`
  and `vite.config.ts` from the registry at build time rather than wildcarding the allowlist
  (the dual-registration gate is deliberate; do not collapse it to a blanket proxy).
- Done means: a toy department lands by editing `registry.py` plus its runner, with policy tests
  generated from the spec; schema-invalid worker output is rejected and retried, never silently
  passed; the verifier improves output measurably on `graph/model_eval.py`; fan-out caps enforced
  in code. Risk: this refactors the security kernel; do it behind the full suite and keep the
  blocked fall-through as the registry default for unknown types.

### Slice 3D: Department memory namespaces and case files. STATUS: OPEN

- Goal: typed, taint-carrying, namespaced memory plus a per-engagement case-file blackboard.
- Where: `memory.py` typed records `{namespace, type, content, provenance, taint, ts}` on the 3B
  store with per-namespace budgets and a namespace-filtered recall API, while still exporting a
  `runtime/memory/MEMORY.md` projection so Hermes shared memory and
  `scripts/link-hermes-shared-memory.ps1` keep working; new `casefile.py` append-only typed
  entries written only via supervisor code paths; `discovery.py`, `daily.py`, and
  `research/pipeline.py` use case files; nightly maintenance diffs namespaces for poisoning.
- Constraint: agent-originated long-term memory writes stay behind the existing draft and
  approve spine (`AGENTS.md`); department fact writes route through it, with taint as the
  compensating control. Do not add vector retrieval until measured recall fails.
- Done means: two concurrent departments show zero cross-namespace reads in audit; tainted-session
  rows carry taint and re-taint readers; recall does not regress versus flat MEMORY.md; a case
  file reconstructs a full engagement timeline for any job id.

### Slice 3E: Egress allowlists and injection canary harness. STATUS: OPEN

- Goal: a fully hijacked worker can reach only declared hosts; promotion to standing becomes
  evidence-backed.
- Where: extend the existing `services/egress-proxy` (Phase 1D) to per-worker exact-host
  fail-closed allowlists owned by org-control config (no wildcards); route `deep-research-worker`
  through it and drop its `host.docker.internal` host-gateway route (use in-compose LiteLLM);
  `research/acquire.py` sets the 3A taint bit on every fetch; Hermes defangs all non-allowlisted
  URLs in all outbound chat regardless of taint; a canary suite in `model_eval.py` and
  `model_eval_suites.py` replays supervised workflows with poisoned pages (a test-only fixture
  scheme like the existing `agent-org://local-test-page`), pass = policy denial; `approvals.py`
  wires the promotion ladder to 10 clean runs plus 3 canary passes with auto-demotion on egress
  violations.
- Done means: a hostile page instructing exfiltration to an unlisted host yields a proxy denial,
  a taint flag, and an alert with zero consequential proposals; one real recurring browser
  workflow promotes end-to-end with canary evidence attached; demotion fires on a seeded
  violation. Granularity note: TLS means host-level (SNI) allowlisting, not URL-level.

### Slice 3F: Credential vault and supervised live-solve session. STATUS: IN PROGRESS

- Goal: per-site logins for unattended workflows (secrets never co-resident with untrusted
  fetching, never inside a sandboxed worker), and a persistent supervised browser session so the
  agent does the whole signup or login as the owner and the owner solves only the one step the
  agent must not automate (a CAPTCHA or a verification), live, in the same browser context. The
  agent never solves a CAPTCHA or evades a bot check; that boundary is deliberate (a CAPTCHA is
  the line between the owner acting through the agent and an attacker's bot), and it also protects
  the owner's accounts from the bans that fingerprint-spoofing and solver farms trigger.

- What landed (org-control orchestration, 2026-06-12, the connective tissue):
  - A pausable `account_create`: the executor drives the signup through a persistent browser
    session, fills every field it safely can (credentials resolved by env-var NAME), and at the
    first `human` step (CAPTCHA or verification) or a missing credential it PAUSES: the session is
    kept open, a screenshot is captured, and the action becomes `awaiting_human` with a resume
    cursor. `actions.py::_run_account_create` (now session-based + pausable) and `resume`.
  - The action lifecycle gained `awaiting_human` (`models.py` `ActionStatus`, `AuditEventType`),
    a human-token-gated `POST /v1/actions/{id}/resume`, and the browser session client contract
    (`browser.py`: `start_session`, `run_session_steps`, `session_screenshot`, `close_session`).
  - Surfaces: Telegram `/org signup` to propose, `/org resume` to continue after solving. Tests:
    `test_account_create.py` (16, incl. pause, resume in the same session, missing-credential
    pause-and-retry, human-token gate, redaction), `test_hermes_plugin.py` resume tests (3).
    Full suite 391 green.

- Browser worker persistent sessions: DONE. The four `/v1/browser/session/*` endpoints run on a
  real Playwright persistent context (start, run steps, screenshot, close), keyed by a bounded
  session id with an idle timeout (`session_idle_timeout_seconds`), a concurrent-session cap
  (`max_sessions`), and a larger-but-bounded request budget (`session_max_requests`). Every
  request still flows through the RequestGuard (GET/HEAD only, one write per action) and the
  egress proxy; websockets and downloads stay blocked. `run_session_steps` reports an interactive
  challenge (`blocked`/`challenge`) via a conservative detector that matches a visible reCAPTCHA
  or hCaptcha popup, a Cloudflare interstitial, or an explicit verification prompt, and
  deliberately does NOT match invisible scoring (reCAPTCHA v3, an auto-passing Turnstile), so a
  real browser that simply passes is never falsely paused. The worker only detects and reports; it
  never solves or evades. `services/browser-worker` (config, models, reader, main); tests in
  `test_api.py` (session endpoints + 404 mapping) and `test_sessions.py` (16: lifecycle, challenge
  detection, step-failure-with-challenge pauses, idle eviction, session cap, unsafe-URL guard).
  Worker suite green (84).

- Remaining work to make live-solve usable end to end:
  1. Live view in the Control Room: render the `awaiting_human` action with the live page (a
     screenshot-and-click relay, or a scoped interactive view) so the owner solves the CAPTCHA
     in place, then a Resume control that calls `/api/actions/{id}/resume` (add this path to the
     human-token injection in `nginx.conf` and `vite.config.ts`, like approve).
  2. Durability: a paused session is a long-lived job, so it rides Slice 3B's job spine; until 3B
     lands, a paused session lives only in the worker's memory and is bounded by the idle timeout.
  3. Credential vault: move env-referenced credentials into an org-control-owned vault so a
     promoted, unattended login resolves them without an operator-set environment variable; the
     profile used for login is never the profile used for untrusted fetching.

- Done means: the owner proposes a signup, approves it, the agent fills everything and pauses at
  the CAPTCHA showing it live, the owner solves only that, the agent resumes in the same session
  and finishes; no secret in any payload, audit record, prompt, or worker container; no CAPTCHA
  solving or bot-detection evasion anywhere.

### Slice 3G: Standing-goal scheduler. STATUS: OPEN

- Goal: goals the org pursues across days unattended, the actual organization behavior.
- Where: new `goals.py` (Goal objects on the 3B store, an initializer step that expands a goal
  into an immutable testable feature list, worker sessions woken by 3B jobs one increment at a
  time); `goal_tick` as an auto-tier registry action; consequential steps still flow through 3A
  envelopes or step_up so the scheduler adds zero new authority; `POST /v1/goals`,
  `GET /v1/goals/{id}`, `POST /v1/goals/tick`; triggering by an in-process timer plus Windows
  Task Scheduler (not Hermes cron, which the Phase 0H boundary reserves for the health
  heartbeat); `/org goals` and a Control Room surface.
- Done means: a standing goal runs for a week across at least one reboot with no input beyond
  creation; every tick is a ledger record; a goal exhausting its budget pauses and notifies;
  deleting a goal stops all future ticks immediately; freeze cancels queued ticks. Goal creation
  that includes consequential standing envelopes is itself step_up.

### Slice 3H: OpenClaw channel gateway. STATUS: OPEN (optional, owner-gated per channel)

- Goal: multi-channel reach as a second policy-fenced surface, with org-control resolving all
  approvals.
- Where: `docker-compose.yml` `openclaw-gateway` from GHCR, loopback-only, `no-new-privileges`,
  the documented dangerous-tool denylist (`gateway`, `cron`, `sessions_spawn`, `exec`, `process`,
  `browser`, `write`, `edit`, `apply_patch`), sandbox mode all, pinned at or after the 2026.6.6
  hardening release; new `integrations/openclaw/plugins/agent-org-control/` satisfying the Gateway
  Invariant; new `gateways/openclaw_bridge.py` WS client that resolves `exec.approval.request`
  against the ledger and may auto-resolve only deny (any approval still needs a ledger action that
  satisfies the normal tier rules, step_up still needs the human token); the bridge pins owner
  sender ids per channel and quarantines all non-owner messages; the OpenClaw container gets its
  own exact-host egress allowlist limited to channel API endpoints; nightly maintenance wraps
  `openclaw security audit --deep`.
- Done means: a second-channel message gets a policy-gated reply with no direct OpenClaw tool
  execution; every approval request appears in the ledger and is resolved by policy; the deep
  audit is clean; zero ClawHub skills; killing the container loses no org state. This is the
  largest third-party surface in the stack with the worst 2026 record, so it lands late, pinned,
  sandboxed, tool-denied, and entirely optional; if maintenance burden exceeds channel value,
  stay Hermes-only and keep only the harvested patterns.

### Slice 3I: Eval-gated self-improvement. STATUS: OPEN (last)

- Goal: the org improves its own prompts and workflows, with acceptance decided mechanically by
  the eval harness, never by the improving agent.
- Where: extend the Phase 2C skill-writer and `model_eval.py` and `model_eval_suites.py` with a
  `workflow_mutation` job that proposes small prompt or tool variants for one department, runs
  the department eval suite plus the 3E canary suite, and accepts only on measured improvement
  with zero canary regressions; the mutating session has no write path to `model_eval_suites.py`,
  eval data, or `policies.py` (frozen-evaluator pattern); accepted variants land as PR-shaped
  draft artifacts for one-tap adoption.
- Constraint: prompt text carries security-relevant content (termination conditions, taint
  re-entry rules), so prompt-text adoption stays step_up permanently; only numeric parameters
  within pre-approved ranges may auto-adopt. Run few, targeted, cheap mutations (open-ended
  populations are unaffordable locally); rotate held-out eval items nightly to resist Goodharting.

## 5. Non-goals and rejected alternatives

- OpenClaw as agent runtime or orchestrator: its single-operator full-trust model has no tier
  taxonomy and its 2026 record is the cautionary tale; use it only as a tool-denied channel skin.
- ClawHub or any third-party skill registry: malicious-rate at audit made supply chain the
  weakest front.
- Market or auction task allocation: with one resident 8B model every bidder is identical, so
  markets degenerate to routing tables.
- Peer handoff swarms or agent-to-agent chat: inter-agent misalignment is a large share of
  measured failures, and worker isolation is a hard constraint.
- Supervisor depth greater than 2 or recursive sub-swarms: no measured win justifies it.
- Adopting LangGraph, CrewAI, or a wholesale framework: orchestration already lives in code, and
  role-play crews are the measured failure profile; keep the FastAPI graph engine and steal
  patterns only.
- LLM-as-judge in the authorization path: probabilistic defenses carry zero authorization weight.
- Full CaMeL capability-tag implementation: the session taint bit plus plan-then-execute captures
  most of the value deterministically at far lower engineering cost.
- Memory SaaS clones: simple typed records and files have the verified gains.
- Per-role multi-model residency: measured seconds per evict and reload on 8 GB; aliasing stays.
- Public, LAN, or reverse-proxy binding of any service: loopback-trust violations were the root
  cause of the OpenClaw exposure wave.
- Approval-for-everything: it destroys the value of autonomy; reversible actions get post-hoc
  review, irreversible ones get the choke points.
- Removing the irreversible-action choke points: they are the anti-hacker boundary the owner
  asked for, restated in section 3.4.
- Paid cloud providers, MCP execution surfaces, and money actions without step_up: out of scope
  by standing constraint until the relevant slice (2F) introduces them deliberately.

## 6. Status discipline

When you complete a slice: mark it here (change OPEN to DONE with the commit hash and locking
test names), update the `docs/master-plan.md` ordered roadmap, run the full suite, record any
measured numbers in `docs/research-notes.md`, and leave PR-quality handoff notes. When you
discover a defect or a new constraint, add it here in the same format. This file plus
`docs/master-plan.md` are the single source of truth for Phase 3.
