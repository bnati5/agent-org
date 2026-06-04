# Phase 0E Personal Autonomy Roadmap

This project is for personal use. The goal is not enterprise compliance. The goal is useful local autonomy that can browse, operate accounts you own, draft and send replies, create accounts when appropriate, and run repeatable tasks without babysitting.

The tradeoff is simple: move fast, keep cheap local-first infrastructure, but keep enough guardrails that the agents do not leak secrets, spend money unexpectedly, spam people, or damage accounts.

## Current stance

Phase 0D has a working control plane:

- Telegram reaches Hermes.
- Hermes calls the repo-owned `agent-org-control` plugin.
- `org-control` creates request IDs, applies policy, invokes the supervisor, and writes audit records.
- LiteLLM and Ollama are the default model path.

Phase 0E should not add a second brain. It should add controlled tool execution behind the existing control plane.

## Runtime choice

Use WSL2 while it works. It is already configured and verified on this machine.

Use native Windows Hermes when WSL2 becomes the blocker, especially for:

- Windows browser control.
- Desktop-app workflows.
- Lower friction with Windows paths.
- Local personal automation where beta rough edges are acceptable.

Do not run both gateways against the same Telegram bot at the same time. Pick one active Hermes runtime per bot token.

## Autonomy ladder

1. Observe
   - Read pages, summarize inbox-like surfaces, inspect public data, inspect local repo state.
   - No external writes.

2. Draft
   - Prepare replies, forms, account setup steps, comments, issues, emails, and messages.
   - Save as drafts or proposed actions.

3. Supervised action
   - Execute a specific external write after a Telegram approval.
   - Examples: send one reply, submit one form, create one account, update one profile field.

4. Trusted recurring action
   - A task class can run without asking every time after several successful supervised runs.
   - Examples: daily research summary, routine issue triage, low-risk reminder replies.

5. Bounded autonomous session
   - The agent can complete a whole workflow with a time limit, tool allowlist, domain allowlist, and action budget.
   - Every action is logged and reversible actions are preferred.

## Practical guardrails

These are not bureaucracy. They keep personal automation from becoming expensive or annoying.

- Separate automation browser profile from your daily browser profile.
- Prefer dedicated service accounts when possible.
- Never store passwords in prompts or audit logs.
- Do not bypass CAPTCHAs, paywalls, account bans, or platform anti-abuse systems.
- Do not automate spam, harassment, credential theft, or fake identity operations.
- Require explicit approval for purchases, payments, subscriptions, financial trades, deleting data, public posts, and messages to real people until that exact workflow earns trust.
- Log every external write with URL, tool, input summary, result summary, and request ID.

## Browser automation route

Use the cheapest working path first:

1. Hermes native Windows browser tool when native Windows Hermes is the active runtime.
2. WSL2 Hermes plus `chrome-devtools-mcp` bridge to Windows Chrome when staying in WSL2.
3. A dedicated Playwright worker for repeatable browser workflows.

For Playwright, use a separate persistent browser profile. Do not point automation at the default Chrome profile.

## Tool rollout order

1. Browser read-only tool, screenshots and page text only.
2. Browser supervised write tool, one click or form submit after approval.
3. Web account workflow tool, domain allowlist and step budget.
4. Messaging draft tool.
5. Messaging send tool with per-contact or per-channel trust rules.
6. n8n workflow harness for repeatable connectors and Telegram approvals.
7. MCP servers, allowlisted one server at a time with explicit tool includes.
8. OpenHands coding worker sandbox for repo-local code work.

## Cheap model route

- Local Ollama remains default for routine work.
- DeepSeek API can be added only after budget counters exist.
- Use cloud models for executive decisions or difficult reasoning, not routine browsing.

## Next implementation slice

Phase 0E should add:

- Tool registry in `org-control`.
- Action ledger for proposed and executed external actions.
- Policy levels for browser read, browser write, account creation, and message sending.
- Telegram approval command for one pending action.
- Browser worker proof of concept against a harmless local test page first.

That gets the system closer to real autonomy without giving a raw chat session unlimited access to every tool on the machine.

## Implemented first slice

The first Phase 0E slice adds an action ledger to `org-control`:

- `POST /v1/actions/propose`
- `GET /v1/actions`
- `GET /v1/actions/{action_id}`
- `POST /v1/actions/{action_id}/approve`
- `POST /v1/actions/{action_id}/reject`
- `POST /v1/actions/{action_id}/execute`

The first executable action was:

```text
action_type=browser_read
target=agent-org://local-test-page
```

That action returns deterministic local test-page content. It proves the policy, audit, persistence, and execution shape.

## Implemented public-web slice

Phase 0O adds a dedicated Playwright browser worker. Public `http` and `https` reads are auto-approved and execute without human approval. The worker runs in a separate container, receives no control-plane tokens, rejects private-network targets, blocks downloads, creates isolated browser contexts, and returns bounded visible text with an optional bounded screenshot artifact.

`browser_write`, `account_create`, and `message_send` can still be proposed and audited, but execution remains blocked until dedicated executors and workflow budgets are added.

Approval is intentionally separate from gateway access. `/v1/actions/{action_id}/approve` requires `X-Agent-Org-Human-Token`, backed by `HUMAN_APPROVAL_TOKEN`. The normal Hermes gateway token cannot approve actions by itself.

Action records are stored under `ACTION_DIR`. Action IDs must be UUIDs, payload size is capped, and obvious secret-bearing fields are redacted before persistence.

## Source notes

- Hermes current docs describe both WSL2 and native Windows paths.
- Hermes MCP docs show tool filtering and a WSL2 to Windows Chrome bridge.
- Playwright recommends a separate browser user data directory for automation instead of the default Chrome profile.
- n8n supports human review for selected AI tool calls, including Telegram as an approval channel.
