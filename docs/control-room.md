# Local Control Room

The Control Room is the local web interface for Agent Org. Telegram stays the quick command surface. The web UI is for status, approval queues, action inspection, and audit review.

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
- List pending proposed actions from `/v1/actions`.
- Approve or deny pending actions.
- Show action details.
- Load the audit trail for any request id.

Execution controls are intentionally not part of this MVP surface. Tool execution remains behind `org-control` and later PRs can add richer flows one feature at a time.

## Current Role

Use Telegram when you want to send a fast command from your phone:

```text
/org hello, run a smoke test
/org actions
/org approve <short-or-full-action-id>
```

Use Control Room when you want to inspect the queue, review audits, and approve actions with more context.
