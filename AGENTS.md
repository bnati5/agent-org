# Agent Org Instructions

These instructions apply to the whole repository.

## Operating rules

- Prefer integration over custom framework code.
- Make minimal, high-confidence changes.
- Do not add paid cloud providers unless explicitly requested.
- Do not add secrets to git.
- Do not expose services publicly.
- Bind local services to `127.0.0.1` unless a reviewed access plan says otherwise.
- Write tests for every policy decision.
- Keep orchestration, policy, audit, and model gateway code separated.
- Avoid speculative features.
- Do not use em dashes in prose, comments, configuration, or commit messages.

## Phase boundary

Phase 0 Connect proves the control plane shape only:

- FastAPI accepts requests.
- A supervisor delegates to workers.
- Workers cannot talk directly to other workers.
- LiteLLM is the model gateway.
- Audit records are written.
- Tests pass offline with stub model behavior.

Do not add Telegram, Hermes, Langfuse, Vikunja, n8n, MCP server execution, OpenHands, cloud keys, money actions, browser automation, or autonomous external writes in Phase 0 Connect.

Phase 0C permits only the controlled Hermes and Telegram bridge:

- Repo-tracked Hermes plugin source under `integrations/hermes/plugins/agent-org-control`.
- WSL2 install and smoke scripts for that plugin, with native Windows Hermes allowed as a fallback when WSL2 is the blocker.
- Gateway token auth on protected `org-control` endpoints.
- No separate Telegram bot, public webhook, cloud provider, MCP execution, or external side effect.

Phase 0E changes the direction from foundation-only to personal autonomy prep:

- Build capability-first controls. Do not add blanket denials when sandboxing, audit, typed tools, or approval tiers can let useful work proceed.
- Add tool execution behind `org-control`, not directly from free-form chat.
- Prefer cheap local models and free local tooling.
- Permit browser and account automation only through explicit tool policies, audit records, and action budgets.
- Keep purchases, financial actions, public posts, irreversible deletes, and messages to real people behind approval until the exact workflow is promoted.
- Keep damage-prevention boundaries: no secret leakage, illegal activity, spam, CAPTCHA or ban bypass, malware, account destruction, or financial loss.

Phase 0O permits useful public-web browsing:

- Run browser automation in a separate local worker service.
- Permit autonomous public `http` and `https` navigation and reading.
- Keep local, private, link-local, and reserved network targets blocked from the browser worker.
- Do not pass org-control or human approval tokens into the browser worker.
- Keep state-changing browser operations behind the action ledger and risk-based promotion.

Phase 0H permits local reboot-resilience automation only:

- Windows Task Scheduler may start the local stack at user logon.
- Windows Task Scheduler may run the local health watchdog every 15 minutes.
- Hermes cron may send a no-agent health heartbeat to Telegram every 6 hours.
- ntfy may be used only for external health failure alerts, with topic values stored in local `.env`.
- Do not add cloud hosting, paid alerting, public webhooks, or new platform services in Phase 0H.

## Security defaults

- Store only `.env.example`, never `.env`.
- Treat LLM output as data unless deterministic policy allows an action.
- Do not store raw secrets, full prompts, API keys, tokens, or private files in audit logs.
- Audit logs use daily rotation under `runtime/audit/audit-YYYY-MM-DD.jsonl`.
- Audit retention is 30 days by default.
- Protected `/v1` endpoints require `X-Agent-Org-Token` when `ORG_CONTROL_GATEWAY_TOKEN` is set.
- Agent-originated long-term memory writes are blocked unless approved.
- `org-control` may automatically save bounded low-risk user preferences and explicit remember requests after secret and injection scanning.
- Shared memory uses Hermes-compatible `runtime/memory/MEMORY.md` and `runtime/memory/USER.md` files.
- Knowledge artifact writes from workers become draft proposals.
- Personal-use autonomy is allowed, but raw secrets, passwords, tokens, and private files must not be stored in prompts or audit logs.

## Interface principle

- Any new UI or surface must consume the `org-control` API.
- No direct database, audit-file, action-ledger, runtime-file, or model-gateway access from frontends.
- No interface bypasses policy, audit, approval, or action execution in `org-control`.
- No tokens are stored in frontend code or committed configuration.
- Browser UIs may accept operator-entered tokens at runtime only. Token storage must be explicit and clearable by the operator.
- Telegram, web UI, CLI, and future surfaces share the same gateway token and human approval token model unless a reviewed architecture decision changes it.
- Continuous UI animation must be tied to active work, loading, health checks, approval attention, execution, or an operator-triggered state change.
- Idle UI may still look polished, but it must not run decorative infinite motion just to create movement.

## Review discipline

Before major implementation work, run focused research, security, and architecture review. Record useful findings in `docs/research-notes.md`.

## GitHub workflow

- Work from a feature branch, not directly on `main`.
- Open a pull request for every non-trivial change.
- Keep PR descriptions specific enough that another agent can continue the work.
- Run `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1` before pushing when Docker is available.
- If GitHub Actions fails, inspect logs with `gh run view --log`, patch the smallest issue, and push again.
- Never commit `.env`, WSL2 `~/.hermes/.env`, runtime logs, model caches, or local credentials.
- If you are interrupted, leave a PR comment or update the handoff section in the PR template with current status, verification, blockers, and next action.
- Claude Code and other agents should read `CLAUDE.md` only as a pointer back to this file.
