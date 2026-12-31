# Local Control Room

The Control Room is the local web interface for Agent Org. Telegram stays the quick command surface. The web UI is now chat-first: ask for work, watch the current run, review outcomes, and approve queued actions without handling service tokens or raw API details.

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

Important: the Control Room proxy injects gateway and human approval headers server-side. Anyone who can reach the served Control Room can use that proxy authority. Use this only on a personal tailnet with device and user ACLs you control. Do not expose approval routes to shared tailnets, public tunnels, or webhook-style public URLs.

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

Dev mode also binds to `127.0.0.1:3000` and proxies only allowlisted `/api/...` paths to `org-control` on `127.0.0.1:8000`.

## Trusted Local Access

The UI no longer asks you to paste service tokens. The local Control Room proxy reads `.env` inside Docker and injects the required `org-control` headers server-side.

Rules:

- Tokens are not stored in source code.
- Tokens are not committed in env files.
- Tokens are not stored in browser `localStorage`.
- The browser calls only allowlisted `/api/...` routes without auth headers.
- The Docker proxy adds `X-Agent-Org-Token` before forwarding to `org-control`.
- The Docker proxy adds `X-Agent-Org-Human-Token` for approval and rejection. Revoking an approved action requires human authorization. A gateway may reject a pending proposal.
- If the API returns 401, run token setup and rebuild the stack.

## Control Room API Allowlist

The Docker proxy exposes only these browser-facing API paths:

- `GET /api/health`
- `GET /api/models`
- `GET /api/actions`
- `GET /api/work-items`
- `POST /api/actions/propose`
- `GET /api/actions/{action_id}`
- `POST /api/actions/{action_id}/approve`
- `POST /api/actions/{action_id}/reject`
- `POST /api/actions/{action_id}/execute`
- `POST /api/browser/read`
- `POST /api/browser/workflow`
- `POST /api/search`
- `POST /api/daily/assist`
- `GET /api/maintenance/reports/latest`
- `POST /api/maintenance/review`
- `POST /api/opportunities/scan`
- `GET /api/audit/{request_id}`
- `POST /api/org/request`

Everything else under `/api/` returns `404`. Browser calls to `/api/org/request` are marked as `control_room` surface calls, so privileged handoff ids are stripped before the response reaches the browser. Do not widen this list without a reviewed architecture decision. The frontend may render status and collect operator input, but `org-control` remains the policy, audit, and execution boundary.

Run this if the trusted proxy token is missing:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

Do not paste tokens into chat, issue comments, docs, or commits.

## What It Can Do Now

- Show `org-control` health.
- Show configured model aliases from `/api/models`.
- Chat with `org-control` from the first screen.
- Show quick prompt chips for common asks.
- Track the selected request as visible work with intake, manager, research, planning, and audit stages.
- Show summarized outcomes in a dedicated panel.
- Let the operator ask follow-up questions about a selected outcome.
- Explain the current agent roles so the operator knows what each part does.
- Create proposed actions through `POST /api/actions/propose`.
- Search the public web through `web_search`, which routes through `org-control` and internal SearXNG.
- Extract rendered public pages through `web_scrape`, which routes through `org-control` and the isolated browser worker.
- Propose supervised multi-step browser workflows through `browser_workflow`.
- Show planned workflow steps before approval and executed step results after execution.
- List pending, approved, completed, rejected, and blocked actions from `/api/actions`.
- Approve or deny pending actions.
- Execute an approved action when `org-control` has a safe executor for it.
- Show current action work, recent items, policy reason, execution eligibility, and result details.
- Load the audit trail for any request id.
- Show the latest maintenance report, failed checks, stale approvals, and draft skill proposals.
- Run a lightweight maintenance review through `org-control` without shell command access from the browser.
- Show repair commands when status checks fail.
- Animate only when something is happening: active work, loading, approval attention, execution, drawer open, or a stage change.
- Use bundled frontend code only. No external fonts, CDNs, analytics, telemetry, or public asset URLs are used.

Tool execution still runs through `org-control`. The Control Room does not run shell commands, touch the database directly, or bypass the policy layer.

## How To Use It

1. Open `http://127.0.0.1:3000`.
2. Type what you want handled in the chat box, or click a quick prompt.
3. Watch `Happening now` for the current stage.
4. Review `Outcomes` when the work finishes.
5. Ask a follow-up in the outcome panel if the result is unclear.
6. Approve or deny items when the page shows `Needs your approval`.
7. Open `Tools` only when you want the detailed queue, audit trail, repair hints, or action composer.

The safe smoke path is:

```text
Create -> Read local page -> Add to queue -> Approve -> Details -> Execute approved action
```

The expected result is the local test page title and text.

The public scrape path is:

```text
Tools -> Extract page -> enter public URL -> Add to queue
```

`web_scrape` is auto-approved and auto-executes after policy validation. Results appear in `Outcomes` with markdown, model cleanup status, links, and metadata when present.

The maintenance path is:

```text
Maintenance -> Review now
```

The expected result is a latest report card with check counts, failed actions, stale approvals, and recommended next actions. It does not run PowerShell from the browser.

The supervised browser workflow path is:

```text
Tools -> Browser workflow -> enter public URL -> add steps -> Add to queue -> Approve -> Execute
```

`browser_workflow` does not auto-execute. It requires approval first and then an explicit execute click. This keeps multi-step browser interaction visible without blocking public reads and searches.

## Self Repair Boundary

The Control Room now shows repair hints when `/api/health` or `/api/models` fails. It does not run repair commands by itself yet. A real self-repair button needs a backend action executor with policy checks, audit records, and a limited command allowlist.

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
