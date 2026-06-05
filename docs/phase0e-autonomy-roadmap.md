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

`account_create` and `message_send` can still be proposed and audited, but execution remains blocked until dedicated executors and workflow budgets are added.

Approval is intentionally separate from gateway access. `/v1/actions/{action_id}/approve` requires `X-Agent-Org-Human-Token`, backed by `HUMAN_APPROVAL_TOKEN`. The normal Hermes gateway token cannot approve actions by itself.

Action records are stored under `ACTION_DIR`. Action IDs must be UUIDs, payload size is capped, and obvious secret-bearing fields are redacted before persistence.

## Implemented supervised-write slice

Phase 0P adds `browser_write`: one bounded browser action (`click`, `type`, `select`, or `submit`) on a public `http` or `https` page, executed through the same isolated worker after a human approves the proposal. Page loads stay `GET`/`HEAD` only, the write window is opened only for the approved step and is consumed after a single write so the post-action settle and reads revert to read-only, and the final URL is re-validated. The resolved-IP public-only check, WebSocket block, download block, request budget, and token isolation are unchanged.

## Capability roadmap (verified next phases)

This is the ordered plan toward the mission. Each phase is a small, shippable slice that reuses the action ledger, policy, and audit spine. The system or a future agent should pick up the next unstarted phase, build it on a feature branch, and open a PR with verification evidence.

1. Web search (`web_search`, tier `auto`) is live. It uses internal SearXNG JSON search, a `SearchExecutor`, an auto-approved policy branch, `POST /v1/search`, Hermes `/org search`, and Control Room action support. Risk: low.
2. Task-aware model routing is live. Code-related tasks use `agentorg-code`, planning and multi-worker synthesis use `agentorg-reason`, simple research stays on `agentorg-default`, and `agentorg-fast-router` remains available for future ambiguous routing. Risk: low.
3. Web scrape (`web_scrape`, tier `auto`) is live. `/v1/browser/extract` returns rendered public-page markdown, visible text, links, metadata, and optional bounded screenshot output from the isolated worker. `org-control` owns optional LLM cleanup, action persistence, audit, and policy. Risk: low.
4. Egress proxy hardening is live. Browser-worker contexts route through internal `egress-proxy`; app-level and proxy-level checks block localhost, private IPs, metadata IPs, Docker host bridge names, Compose service names, and non-web ports. Risk: low to medium.
5. Opportunity-discovery department is live (Slice 2A). Specialized workers (scout, scrape, triage, verify, report) run through `DiscoveryRunner`, the `opportunity_scan` action type, `POST /v1/opportunities/scan`, and a Control Room panel. Workers submit only to the supervisor; the worker-to-worker block stays. See [phase2a-opportunity-department.md](phase2a-opportunity-department.md). Risk: medium.
6. Parallel multi-agent execution is live (Slice 2A). Independent per-lead work runs concurrently through the bounded `graph/pool.run_parallel` thread pool that converges before report synthesis, preserving per-worker audit and policy writes. Risk: medium.
7. Nightly maintenance cron. Add a scheduled GitHub Actions job that runs dependency audits and the test suites and opens a PR or issue on findings. It proposes, it never auto-merges. Risk: low.
8. Open-source tool scout and security lab. Discover public GitHub repos, shallow-clone into ignored quarantine, and run read-only scanners (for example `pip-audit`, `osv-scanner`, then `trivy` and `semgrep`) in a separate network-isolated worker hardened like the browser worker. A security verdict gates a developer patch at `step_up`. Never execute cloned code in `org-control`. Build scan-only first, patch-and-promote second. Risk: high; do not rush.

Promotions toward `auto` or `supervised` happen only after a workflow runs cleanly under approval several times. High-impact and irreversible actions stay `step_up`.

## Source notes

- Hermes current docs describe both WSL2 and native Windows paths.
- Hermes MCP docs show tool filtering and a WSL2 to Windows Chrome bridge.
- Playwright recommends a separate browser user data directory for automation instead of the default Chrome profile.
- n8n supports human review for selected AI tool calls, including Telegram as an approval channel.
