# org-control

`org-control` is the thin control plane for Phase 0 Connect.

It owns:

- Policy decisions.
- Audit records.
- Request IDs.
- Supervisor orchestration.
- The model gateway adapter boundary.
- Task-aware local model alias routing.
- Phase 0E action proposals and the local test-page action executor.

It does not own:

- Provider secrets.
- Telegram.
- Browser automation.
- MCP server execution.
- Money movement.
- Public exposure.

## Phase 0E action ledger

The action ledger stores proposed actions under `ACTION_DIR`. Approvals require `X-Agent-Org-Human-Token`; gateway auth alone is not enough.

These actions execute:

```text
action_type=browser_read
target=agent-org://local-test-page   # harmless local smoke target

action_type=browser_read
target=https://<public-host>/...     # public read via the isolated browser-worker

action_type=browser_write
target=https://<public-host>/...     # one bounded click/type/select/submit, human-approved

action_type=web_search
target=<public search query>         # public search via internal SearXNG

action_type=web_scrape
target=https://<public-host>/...     # rendered markdown extract via browser-worker
```

`web_search` is auto-approved after query validation and executes through internal SearXNG. `browser_read` against public URLs is auto-approved within the isolated worker. `web_scrape` is auto-approved for public URLs, extracts rendered page evidence through the isolated worker, and runs optional markdown cleanup in `org-control` so the worker receives no model or token access. `browser_write` is supervised: it can be proposed and audited, but executes one bounded browser action only after a human approves it via `POST /v1/browser/action` or the ledger. Other higher-risk actions remain proposal and audit only until a dedicated executor is added.

## Run

```powershell
uv sync --extra dev
uv run --extra dev pytest
uv run uvicorn org_control.main:app --host 127.0.0.1 --port 8000 --reload
```
