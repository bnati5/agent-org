# Local Control Room

The Control Room is the local rich interface for Agent Org. Telegram stays the quick command surface. The web UI is for dashboards, approval queues, action inspection, and audit review.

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

The UI needs the local gateway token for protected API calls and the human approval token for approval actions. Both are entered into the browser. The gateway token is stored in local browser storage. The human approval token is stored only in the current browser session.

Use the values from your local `.env`:

```text
ORG_CONTROL_GATEWAY_TOKEN
HUMAN_APPROVAL_TOKEN
```

Do not paste tokens into chat, issue comments, docs, or commits.

## What It Can Do Now

- Show `org-control` health and readiness.
- Show configured model aliases.
- Send a structured org request through the existing supervisor path.
- List proposed, approved, rejected, executed, and blocked actions.
- Propose controlled actions.
- Approve, deny, and execute approved actions through the protected API.
- Load the audit trail for an action request.

Only the safe local `browser_read` target `agent-org://local-test-page` has a real executor. Higher-risk actions can be proposed and audited, but execution remains blocked until later phases add bounded tool executors.

## Current Role

Use Telegram when you want to send a fast command from your phone:

```text
/org hello, run a smoke test
/org actions
/org approve <short-or-full-action-id>
```

Use Control Room when you want to inspect the queue, review audits, and approve actions with more context.
