# Guardrails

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
