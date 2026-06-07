# Phase 2D Browser Workflows

Phase 2D adds supervised multi-step browser workflows. This is the first slice where the system can interact with a public web page across several bounded steps in one browser context.

## What Shipped

- `browser-worker` exposes `POST /v1/browser/workflow`.
- `org-control` exposes `POST /v1/browser/workflow` as a proposal endpoint.
- `browser_workflow` actions are ledger-backed and require human approval before execution.
- Existing `POST /v1/actions/{action_id}/approve` records approval.
- Existing `POST /v1/actions/{action_id}/execute` runs the approved workflow.
- Control Room includes a workflow builder in the action composer.
- Hermes supports `/org workflow <url> <json_steps>` and `/org execute <id>`.

## Boundary

This PR does not add persistent browser profiles, unattended account creation, CAPTCHA handling, money actions, public posts, or messages to real people.

Browser targets stay public-only. `localhost`, private IPs, link-local ranges, metadata IPs, unsafe redirects, downloads, and WebSockets remain blocked by the browser-worker policy and egress path.

## Workflow Shape

Each workflow starts at one public URL and contains 1 to 8 steps. Supported step actions:

- `click`
- `type`
- `select`
- `submit`

Each step has a CSS selector. `type` may include text. `select` may include value. A note may explain the intent.

Example payload:

```json
{
  "url": "https://example.com/form",
  "steps": [
    {
      "action": "type",
      "selector": "#name",
      "text": "Nathy",
      "note": "Fill name."
    },
    {
      "action": "submit",
      "selector": "form",
      "note": "Submit form."
    }
  ],
  "source": "control_room"
}
```

## Operator Flow

Control Room:

1. Open `http://127.0.0.1:3000`.
2. Open `Tools`.
3. Choose `Browser workflow`.
4. Enter the public URL and steps.
5. Add it to the queue.
6. Review the planned steps.
7. Approve the action.
8. Execute the approved action.
9. Review the executed step results and final page evidence.

Telegram:

```text
/org workflow https://example.com/form [{"action":"type","selector":"#name","text":"Nathy"},{"action":"submit","selector":"form"}]
/org approve <action_id>
/org execute <action_id>
```

Approval and execution are intentionally separate for `browser_workflow`. Telegram approval records the human decision only. It does not silently run the workflow.

## Audit And Result Storage

The action ledger stores:

- planned steps in the action payload,
- bounded execution result after execution,
- per-step result status,
- final URL,
- title,
- visible text,
- optional screenshot metadata when requested.

Audit records include proposal, approval, execution, failure, and policy blocks. Secret-shaped typed content is rejected before proposal.

## Verification

Targeted checks:

```powershell
cd C:\Projects\agent-org\services\browser-worker
uv run --extra dev pytest tests/test_api.py tests/test_reader.py

cd C:\Projects\agent-org\services\org-control
uv run --extra dev pytest tests/test_browser.py tests/test_actions.py tests/test_hermes_plugin.py

cd C:\Projects\agent-org\apps\control-room
npm run build
```

Full local verification:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-control-room.ps1
```

## Next Slice

Persistent automation profiles and reusable account-creation templates should wait until several supervised workflow runs complete cleanly. Phase 2E remains the OSS tool scout and security lab.
