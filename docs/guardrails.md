# Guardrails

## Capability-first classification

The direction is capability-first. "Remove the guardrails" means remove friction, not protection. Each control is classified so future work relaxes the right things and never weakens the wrong ones.

Never remove (damage-prevention, zero capability cost). These prevent exactly the harms we refuse: legal trouble, leaked credentials that drain accounts, lost money, and illegal acts.

- Resolved-IP public-only SSRF check in the browser worker, including post-navigation and post-action re-validation. Single strongest control in the repo.
- Separate human-approval token with constant-time compare and an `actor == "human"` restriction on approve.
- Secret redaction in audit logs, action records, memory, and the chat boundary.
- `127.0.0.1`-only bindings and the unpublished, capability-dropped, seccomp, no-new-privileges, non-root browser worker.
- Token isolation. Never pass the gateway or human token into any isolated worker.
- `secret_access` and `self_permission_escalation` denials.
- Memory secret, prompt-injection, and bidi-unicode validation.
- The blocked tier: illegal activity, credential theft, spam, CAPTCHA or ban evasion, malware, fraud, moving money without explicit approval.

Reshape or relax (friction with no real damage-prevention value).

- Per-action human approval on all `browser_write`. Add an impact dimension so low-impact public interaction (non-submit click, in-page search typing, dropdown select) is `auto` or `supervised` under a budget, while submit, identity or payment account creation, credential-bearing posts, and messaging real people stay `step_up`.
- Blanket `external_tool` deny. Reshape into an allowlisted, audited tool-execution tier. Keep the `secret_access` and `self_permission_escalation` denials untouched.
- Default-deny on unlisted action types. Keep default-deny as the backstop, but expand the allowlist with `web_search`, `web_scrape`, `repo_clone`, `repo_scan`, `code_patch`, and `opportunity_report`, each tiered and audited.
- Unconditional WebSocket close in browser contexts. Route WebSocket targets through the same resolved-IP host check so live and SPA sites work while private-network targets stay blocked.
- Resource caps that are runaway guards, not damage-prevention (browser request budget, page text and screenshot caps, navigation and request timeouts). These may be raised, but only in lockstep across the worker caps and the org-control response and timeout caps, and they must stay finite.

## Communication matrix

Allowed:

- `user or hermes -> org_control`
- `org_control -> executive_manager`
- `executive_manager -> department_manager`
- `department_manager -> worker_agent`
- `worker_agent -> same_department_manager`
- `manager_agent -> manager_agent` through `org_control`
- `worker_agent -> read knowledge_artifacts` where status is `approved`
- `manager_agent -> approve knowledge_artifact` where status is `draft`
- `human -> approve knowledge_artifact` where status is `draft`

Blocked:

- `worker_agent -> worker_agent` direct
- `worker_agent -> different_department_worker` direct
- `worker_agent -> executive_manager` direct
- `any_agent -> external_tool` without `org_control` approval
- `any_agent -> long_term_memory` write without approval
- `any_agent -> secret` access
- `any_agent -> self_permission_escalation`
- `worker_agent -> write knowledge_artifacts`, which must become a draft proposal

## Permission levels

1. Read-only: inspect allowed local and public data only.
2. Draft: produce plans, summaries, and queued proposals only.
3. Sandbox: write only inside approved sandbox paths.
4. Supervised external: external actions after policy and approval.
5. Bounded autonomous: recurring or bounded low-risk actions after the task class earns trust.

Phase 0 defaults to levels 1 and 2 only.

Phase 0E starts adding levels 3 and 4 for personal automation. Level 5 is allowed only per task class, with a tool allowlist, domain allowlist, action budget, and audit trail.

## Audit policy

- Audit records are JSONL.
- Files rotate daily as `audit-YYYY-MM-DD.jsonl`.
- Retention is 30 days.
- Raw secrets are never stored.
- Message summaries are redacted and truncated.
- Audit metadata is recursively redacted by `AuditLogger`.

## Gateway authentication

- `/health` and `/ready` are unauthenticated.
- Protected `/v1` endpoints require `X-Agent-Org-Token` when `ORG_CONTROL_GATEWAY_TOKEN` is configured.
- Action approval requires `X-Agent-Org-Human-Token` when `HUMAN_APPROVAL_TOKEN` is configured.
- Token comparison uses constant-time comparison.
- Telegram and Hermes tokens live in WSL2 `~/.hermes/.env`, not in git.

## Hermes Telegram path

- `/org <request>` is the controlled Telegram entrypoint.
- Hermes forwards requests to `org-control`; it does not issue approvals.
- `/org remember <fact>` stores a bounded low-risk memory through `org-control`.
- `/org memories` lists shared memories.
- Handoff IDs are not returned to Telegram.
- Non-`agentorg_request` tool calls are blocked in Telegram contexts by the plugin hook.
- Telegram access uses numeric `TELEGRAM_ALLOWED_USERS`.

## Future approval workflow

Vikunja and Telegram will provide human approval later. Until then, policy returns `required_approval_level` and blocks the action.

## Personal autonomy guardrails

- Browser automation should use a separate automation profile when possible.
- External writes are logged as actions with request IDs.
- The gateway token can propose actions, but it cannot approve actions.
- Purchases, payments, subscriptions, financial trades, public posts, irreversible deletes, and messages to real people require approval until the exact workflow is promoted.
- Agents must not bypass CAPTCHAs, paywalls, bans, rate limits, or platform anti-abuse systems.
- Secrets stay in local env files or provider credential stores, not in prompts or audit logs.

## Shared memory guardrails

- `org-control` is the only automatic writer for shared long-term memory.
- Workers cannot write shared memory directly.
- Explicit remember requests and stable profile facts may be stored automatically after scanning.
- Secret-shaped and prompt-injection-shaped entries are rejected.
- Shared memory stays bounded and local under `runtime/memory`.
- Recent request history stores only bounded redacted summaries, never raw transcripts.
- WSL2 Hermes links to the same memory directory so Telegram and Control Room use one source of truth.
