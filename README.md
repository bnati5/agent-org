# Agent Org

Agent Org is a local-first personal assistant for researching public sources, drafting replies and supervising browser workflows. The Control Room and Telegram share one API, action history and approval policy.

**[Take the code tour](docs/code-tour.md)** | [Run locally](docs/operations.md) | [Security boundaries](SECURITY.md)

![Control Room with a draft request on the left and a previous planning outcome on the right](docs/images/control-room.png)

Control Room with fictional data and simulated API responses. The [walkthrough](docs/code-tour.md) shows the resulting draft and how to test the workflow without live accounts.

## Architecture

```mermaid
flowchart LR
    UI[Control Room] --> API[org-control]
    Telegram --> Hermes --> API
    API --> Ledger[Action ledger and audit]
    API --> Supervisor[LangGraph supervisor] --> LiteLLM --> Ollama
    API --> Browser[Browser worker] --> Proxy[Egress proxy] --> Web[Public web]
```

## Try it

With Python 3.12 and uv, run `uv run --directory services/org-control --frozen --extra dev pytest -q` from the repo root. This exercises the control plane without live credentials or a GPU. Stub responses test routing, not model quality.

For a running installation, follow [operations](docs/operations.md) from the primary checkout only. Open [Control Room](http://127.0.0.1:3000), paste a fictional meeting note into Daily Assistant and request a draft reply. Check the result and look up its request ID in the audit viewer. Nothing is sent. Keep the application on loopback: the local proxy supplies privileged credentials.

## What runs now

- `org-control`, a FastAPI service.
- A LangGraph supervisor pattern with one manager and two workers.
- A deterministic policy layer.
- Daily JSONL audit logs.
- LiteLLM as the model gateway.
- Offline stub model behavior for tests.
- Repo-tracked Hermes plugin source for the controlled `/org` Telegram path.
- Local Control Room web UI for chat, dashboards, action creation, approvals, repair hints, and audit review.
- Shared Hermes-compatible persistent memory across Telegram and Control Room.
- Isolated Playwright browser worker for autonomous public-web reads, rendered markdown extraction, supervised single-action writes, and human-approved multi-step browser workflows.
- Internal egress proxy that forces browser-worker web traffic through public-web target validation.
- Opportunity Scout department: a parallel team (scout, scrape, triage, verify, report) that finds and ranks money and value opportunities and returns a summarized, sourced report through `POST /v1/opportunities/scan` and the Control Room.
- Daily Assistant department: a draft-only team that summarizes pasted text and public URLs, extracts decisions, suggests next actions, and drafts replies through `POST /v1/daily/assist`, Control Room, and Hermes `/org assist`.
- Nightly Maintenance layer: local and GitHub maintenance reports, action-ledger review, stale approval detection, draft skill proposals, Control Room maintenance panel, and Hermes `/org maintenance`.

## What does not run yet

Langfuse, Vikunja, n8n, MCP servers, OpenHands, and DeepSeek are documented future integration targets. Hermes and Telegram are prepared in Phase 0C, but they are not active by default without local Hermes setup and private tokens.

## Development history

The phase notes below document incremental milestones, starting at `67e292e`. For current behavior, use the [code tour](docs/code-tour.md), tests and [CI workflow](.github/workflows/ci.yml). The [master plan](docs/master-plan.md) includes future work.

## GitHub Workflow

The durable collaboration surface is the private GitHub repo `bnati5/agent-org`.

- Work on feature branches.
- Open PRs for non-trivial changes.
- Let CI run before merge.
- Leave a handoff note in the PR when another agent may need to continue.

Continuation docs:

- [docs/github-workflow.md](docs/github-workflow.md)
- [docs/github-ops.md](docs/github-ops.md)
- [docs/agent-handoff.md](docs/agent-handoff.md)

## Antigravity

Open `C:\Projects\agent-org`, not `C:\Projects`.

Antigravity and Gemini-based tools should read `GEMINI.md`, then follow `AGENTS.md` as the authoritative repo instructions. Context exclusion files are tracked as `.aiexclude`, `.geminiignore`, and `.antigravityignore` so local secrets, runtime logs, caches, and virtual environments stay out of agent context.

See [docs/antigravity.md](docs/antigravity.md).

## Hardening

Run the full hardening verification from the repo root:

```powershell
.\scripts\verify.ps1
```

If PowerShell blocks local scripts on this machine, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

This checks tests, tracked-file safety, Docker Compose, localhost port binding, service readiness, and API smoke behavior.

If `ORG_CONTROL_GATEWAY_TOKEN` is set in `.env`, protected `/v1` smoke calls use it through the `X-Agent-Org-Token` header. `verify.ps1` requires this token to be present.

## Setup

```powershell
cd C:\Projects\agent-org
if (!(Test-Path .env)) { Copy-Item .env.example .env }
cd services\org-control
uv sync --extra dev
uv run --extra dev pytest
```

## Run locally

```powershell
cd C:\Projects\agent-org\services\org-control
uv run uvicorn org_control.main:app --host 127.0.0.1 --port 8000 --reload
```

Then test:

```powershell
curl http://127.0.0.1:8000/health
curl -H "X-Agent-Org-Token: <token-if-configured>" http://127.0.0.1:8000/v1/models
```

## Docker

Docker Desktop must be running first.

```powershell
cd C:\Projects\agent-org
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Replace template credentials with distinct private values before continuing.
docker compose config --quiet
docker compose up -d --build
```

`.env.example` is a safe template. `.env` is required for Docker runtime and must not be committed.

For Phase 0C, set `ORG_CONTROL_GATEWAY_TOKEN` in `.env` before using Hermes. Keep the same value in WSL2 `~/.hermes/.env` as `AGENT_ORG_CONTROL_TOKEN`.

All exposed ports bind to `127.0.0.1`.

## Startup Automation

Install the Windows logon task so Docker, Control Room, and WSL2 Hermes start without manual commands after you log in:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-startup-task.ps1
```

See [docs/startup-automation.md](docs/startup-automation.md).

## Hermes And Telegram

Phase 0C connects Hermes and Telegram through a repo-owned Hermes plugin. WSL2 is the current verified runtime. Native Windows Hermes is an accepted beta fallback when WSL2 becomes the blocker.

Check both Hermes runtimes with:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-hermes-runtime.ps1
```

Install the plugin into WSL2 with:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin.ps1
```

Link WSL2 Hermes to the shared Agent Org memory directory once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\link-hermes-shared-memory.ps1
```

Run the optional smoke check with:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-hermes-org-control.ps1
```

See [docs/phase0c-hermes-telegram.md](docs/phase0c-hermes-telegram.md).
See [docs/shared-memory.md](docs/shared-memory.md).

Install the plugin into native Windows Hermes with:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin-native.ps1
```

## Live Ops Closure

Phase 0D proves the local operation path with protected `org-control`, WSL2 Hermes, plugin parity, audit visibility, and restart recovery.

Prepare the protected gateway token and human approval token, then mirror both into WSL2:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

Run live-ops verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\harden-hermes-agentorg-config.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
```

For live Telegram acceptance, add `TELEGRAM_BOT_TOKEN` and numeric `TELEGRAM_ALLOWED_USERS` to WSL2 `~/.hermes/.env`, start Hermes gateway, then run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\configure-hermes-telegram-env.ps1 -RunVerification
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireTelegramEnv -RequireGatewayActive
```

See [docs/phase0d-live-ops.md](docs/phase0d-live-ops.md).

## Local Control Room

Telegram is the fast phone command surface. The Control Room is the local web UI for chat-first control: ask for work, watch the current run, review summarized outcomes, and approve queued actions.

Start it with the rest of the stack:

```powershell
cd C:\Projects\agent-org
docker compose up -d --build
```

Open `http://127.0.0.1:3000`.

The Control Room Docker proxy reads distinct `ORG_CONTROL_GATEWAY_TOKEN` and `HUMAN_APPROVAL_TOKEN` values from local `.env`. It supplies the gateway token on allowlisted API routes and the human token for approval and rejection. A gateway alone can reject a proposal but cannot revoke approval. Tokens do not belong in Git or browser storage.

Verify the Control Room path:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-control-room.ps1
```

See [docs/control-room.md](docs/control-room.md).

## Reboot Resilience

Phase 0H adds startup verification, a Hermes Telegram heartbeat, and an external ntfy watchdog.

Install or refresh it from the repo root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-heartbeat-cron.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-watchdog-task.ps1 -RunNow
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
```

See [docs/phase0h-reboot-resilience.md](docs/phase0h-reboot-resilience.md).

## Nightly Maintenance

Run a local maintenance report:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-maintenance.ps1 -Mode Local -NoDockerSmoke
```

Install the nightly Windows scheduled task:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-maintenance-task.ps1
```

Open Control Room and use the Maintenance panel, or ask Telegram:

```text
/org maintenance
/org maintenance review
```

See [docs/phase2c-nightly-maintenance.md](docs/phase2c-nightly-maintenance.md).

Current Control Room workflow:

1. Type a request in the chat box, or click a quick prompt.
2. Watch the current run in `Happening now`.
3. Review completed work in `Outcomes`.
4. Ask follow-up questions about a selected outcome.
5. Approve or deny queued actions when the UI asks.
6. Open `Tools` only for detailed queue, audit, repair, or action creation work.

Supervised browser workflows:

1. Open `Tools`.
2. Choose `Browser workflow`.
3. Enter a public URL and up to eight steps.
4. Add the action to the queue.
5. Approve it.
6. Execute the approved workflow.

Telegram workflow commands:

```text
/org workflow <url> <json_steps>
/org approve <action_id>
/org execute <action_id>
```

See [docs/phase2d-browser-workflows.md](docs/phase2d-browser-workflows.md).

## Autonomy Direction

This is a personal-use system. The direction is capability-first, not blocker-first. The agent organization should browse the public web, discover opportunities, inspect open-source tools, draft account and browser workflows, and improve itself through branches, PRs, tests, and handoff notes.

The rule is not "deny useful work." The rule is "route useful work through `org-control` with the right damage-prevention controls." The system must not leak secrets, perform illegal activity, create spam, bypass CAPTCHAs or bans, move money, destroy accounts, or send real-person messages without the required approval tier. Everything else should be made possible through sandboxing, audit, bounded execution, and workflow promotion.

"Remove the guardrails" means remove friction (per-keystroke approval on benign clicks, blanket tool denials, over-low resource caps, stale phase prose), not remove protection. The controls that prevent legal trouble, leaked credentials, lost money, and illegal acts cost nothing in capability and stay.

Actions map to four tiers:

- `auto`: low-risk, reversible, public-only work runs without a human and is audited (public web reads, web search, benign in-page interaction within a budget).
- `supervised`: low-impact multi-step browser flows run under a single approved session within an action budget.
- `step_up`: high-impact or irreversible actions require the human-approval token (form submit, account creation tied to identity or payment, messaging real people, code patches that land, purchases, deletes).
- `blocked`: never permitted (illegal activity, credential theft, spam, CAPTCHA or ban evasion, malware, fraud, moving money without explicit approval, secret access, self permission escalation).

The Opportunity Scout department, Daily Assistant department, and Nightly Maintenance layer are now live, alongside local web search, task-aware model routing, rendered markdown scraping, and egress proxy hardening. The next capabilities on the roadmap are multi-step human-like browser workflows and an open-source tool scout with a sandboxed security lab. The durable north star and ordered roadmap live in [docs/master-plan.md](docs/master-plan.md); the current slices are documented in [docs/phase2a-opportunity-department.md](docs/phase2a-opportunity-department.md), [docs/phase2a2-local-deep-researcher.md](docs/phase2a2-local-deep-researcher.md), [docs/phase2b-daily-life-assistant.md](docs/phase2b-daily-life-assistant.md), and [docs/phase2c-nightly-maintenance.md](docs/phase2c-nightly-maintenance.md). See also [docs/phase0e-autonomy-roadmap.md](docs/phase0e-autonomy-roadmap.md).

Phase 0E now includes the first action ledger endpoints:

- `POST /v1/actions/propose`
- `GET /v1/actions`
- `GET /v1/actions/{action_id}`
- `POST /v1/actions/{action_id}/approve`
- `POST /v1/actions/{action_id}/reject`
- `POST /v1/actions/{action_id}/execute`

`web_search` executes through internal SearXNG and returns bounded public search results through `org-control`. `browser_read` against public `http` and `https` URLs now executes through the isolated `browser-worker` service and internal `egress-proxy`. `web_scrape` extracts rendered public pages into bounded markdown, links, metadata, and optional screenshot output, then lets `org-control` run optional model cleanup. `browser_read` against `agent-org://local-test-page` remains a harmless local approval smoke target. `browser_write` now executes one bounded browser action (click, type, select, or submit) on a public `http` or `https` page through the same isolated worker, but only after a human approves the proposed action; the worker keeps page loads read-only and opens the write window for a single approved step. Supervised account creation supports human checkpoints. Message sending has no executor.
`daily_assist` is auto-approved because it performs no external writes. It processes pasted text through transient ignored files under `runtime/daily-inputs/`, deletes them after execution or failure, and persists only bounded summaries, drafts, key points, next actions, sources, and worker stages.
Approving an action requires `X-Agent-Org-Human-Token` matching `HUMAN_APPROVAL_TOKEN`; the gateway token alone cannot approve actions. Hermes reads this as `AGENT_ORG_CONTROL_HUMAN_TOKEN`, which `scripts\setup-org-control-token.ps1 -MirrorToHermes` mirrors into WSL2 without printing it.

Use public browsing from Telegram:

```text
/org browse https://www.iana.org/
/org extract https://www.iana.org/
/org assist summarize this and draft a concise reply
```

Use public browsing from the Control Room by opening `Tools`, choosing `Read website` or `Extract page`, and entering the URL.

Run an opportunity scan from the Control Room by typing a topic into the Opportunity Scout panel and clicking `Find`, or call it directly:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/opportunities/scan `
  -Headers @{ "X-Agent-Org-Token" = "<token-if-configured>" } `
  -ContentType application/json `
  -Body '{"topic":"newsletter monetization for developers","max_leads":3}'
```

Run the Daily Assistant from the Control Room by pasting text into the Daily Assistant panel, adding optional public URLs, and clicking `Handle`, or call it directly:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/daily/assist `
  -Headers @{ "X-Agent-Org-Token" = "<token-if-configured>" } `
  -ContentType application/json `
  -Body '{"task":"summarize and draft a friendly reply","content":"Paste text here","tone":"friendly"}'
```

## Example request

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/org/request `
  -Headers @{ "X-Agent-Org-Token" = "<token-if-configured>" } `
  -ContentType application/json `
  -Body '{"message":"Research a simple local agent control plan and produce implementation steps.","department":"phase0"}'
```
