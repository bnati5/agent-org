# Local Control Room

The Control Room is the local web interface for Agent Org. Telegram stays the quick command surface. The web UI is for status, agent requests, action creation, approval queues, work tracking, repair hints, and audit review.

## Run With Docker

From the repo root:

```powershell
cd C:\Projects\agent-org
docker compose up -d --build
```

Open:

```text
http://127.0.0.1:3000
```

The service is bound to localhost only.

For private phone access, use Tailscale Serve to proxy the local service over your tailnet:

```powershell
tailscale serve 3000
```

Keep Docker bound to `127.0.0.1:3000`. Tailscale Serve forwards from your tailnet to the local service without changing the Docker port binding.

Verify the page, API proxy, approval path, and local executor:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-control-room.ps1
```

## Run In Dev Mode

```powershell
cd C:\Projects\agent-org\apps\control-room
npm install
npm run dev
```

Dev mode also binds to `127.0.0.1:3000` and proxies `/api` to `org-control` on `127.0.0.1:8000`.

## Tokens

The UI needs the local gateway token for protected API calls and the human approval token for approval actions. Both are entered into the browser at runtime and stored in browser `localStorage` only after you press Save.

Token handling rules:

- Tokens are not stored in source code.
- Tokens are not committed in env files.
- Saved tokens are shown only by their last four characters.
- Use Clear tokens to remove both tokens from this browser.
- If the API returns 401, re-enter the tokens in Settings.

Use the values from your local `.env`:

```text
ORG_CONTROL_GATEWAY_TOKEN
HUMAN_APPROVAL_TOKEN
```

Do not paste tokens into chat, issue comments, docs, or commits.

## What It Can Do Now

- Show `org-control` health.
- Show configured model aliases from `/v1/models`.
- Send a request to `org-control` and show the manager plus worker summaries.
- Explain the current agent roles so the operator knows what each part does.
- Create proposed actions through `POST /v1/actions/propose`.
- List pending proposed actions from `/v1/actions`.
- Approve or deny pending actions.
- Execute an approved action when `org-control` has a safe executor for it.
- Summarize current action work by status and show recent items.
- Show action details.
- Load the audit trail for any request id.
- Show repair commands when status checks fail.

Tool execution still runs through `org-control`. The Control Room does not run shell commands, touch the database directly, or bypass the policy layer.

## How To Use It

1. Open `http://127.0.0.1:3000`.
2. Paste `ORG_CONTROL_GATEWAY_TOKEN` and `HUMAN_APPROVAL_TOKEN` into Settings.
3. Press Save tokens.
4. Use Ask the org to send a local request and get a `request_id`.
5. Use Create to propose a test action.
6. Use Pending actions to approve or deny proposed work.
7. Use Details to execute an approved action when the backend allows it.
8. Use Audit to inspect the request history.

The safe smoke path is:

```text
Create -> Read local page -> Add to queue -> Approve -> Details -> Execute approved action
```

The expected result is the local test page title and text.

## Self Repair Boundary

The Control Room now shows repair hints when `/health` or `/v1/models` fails. It does not run repair commands by itself yet. A real self-repair button needs a backend action executor with policy checks, audit records, and a limited command allowlist.

Current manual repair checks:

```powershell
docker compose ps
docker compose up -d --build
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

## Current Role

Use Telegram when you want to send a fast command from your phone:

```text
/org hello, run a smoke test
/org actions
/org approve <short-or-full-action-id>
```

Use Control Room when you want to inspect the queue, review audits, and approve actions with more context.
