# ADR 0003: Isolated Public Web Browser Worker

## Status

Accepted.

## Decision

Public web browsing runs in a separate `browser-worker` service, not inside `org-control`, Hermes, Telegram, or the Control Room.

`org-control` owns policy, audit, approval, and action state. The browser worker owns only bounded page reads, page extraction, and approved single-step browser actions. It receives a URL and optional screenshot flag, creates a fresh Playwright Chromium context, routes the context through the internal egress proxy, extracts the page, and returns a bounded result.

The browser worker must not receive:

- `ORG_CONTROL_GATEWAY_TOKEN`
- `HUMAN_APPROVAL_TOKEN`
- Telegram tokens
- repo mounts
- private runtime files
- host browser profiles

## Why

The system needs real internet access. Blocking public browsing would defeat the opportunity-scanning mission. Putting Chromium directly inside the control plane would also be wrong, because hostile pages could target local services, secrets, or files.

The isolated worker lets routine public reads run autonomously while keeping damage-prevention boundaries:

- only `http` and `https`
- no credentials in URLs
- no localhost, private, link-local, or reserved network targets
- redirect and subresource checks before each request
- no downloads
- no WebSockets
- no service workers
- every Playwright context uses `egress-proxy`
- proxy-level public-target validation before outbound sockets
- bounded text and screenshot output
- no control-plane tokens in the worker environment

## Consequences

Public `browser_read` actions can be auto-approved and executed. Browser writes, account creation, public posts, purchases, financial operations, and real-person messages remain typed actions with higher approval tiers until specific workflows earn promotion.

Future browser write work must extend this worker or add a sibling worker with persistent automation profiles under `runtime/browser-profiles/`. It must not use the operator's daily browser profile.
