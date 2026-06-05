# browser-worker

Local-only FastAPI worker for bounded public-web reads with Playwright Chromium.
The worker creates a fresh browser context for every request and does not need a
published host port. In Docker, every browser context is routed through the
internal `egress-proxy` service.

## API

- `GET /health`
- `POST /v1/browser/read` with `{"url":"https://www.iana.org/"}`
- Optional screenshot capture with `{"url":"https://www.iana.org/","include_screenshot":true}`
- `POST /v1/browser/extract` with `{"url":"https://www.iana.org/"}`
- `POST /v1/browser/action` with `{"url":"https://example.com/form","action":"click","selector":"#submit"}`

The read endpoint returns the final HTTP status code, final URL, page title, and
visible body text. String fields, screenshots, request count, and request
duration are bounded.

The extract endpoint is also read-only. It returns the same page identity fields
plus bounded visible text, rendered markdown, HTTP and HTTPS links, metadata,
and an optional bounded screenshot. It does not run model cleanup. `org-control`
owns cleanup, action persistence, audit, and policy.

The action endpoint performs exactly one bounded interaction (`click`, `type`,
`select`, or `submit`) against a single approved page, then returns the same
bounded page result as a read. `type` requires `text`; `select` requires
`value`. The selector and payload are length-bounded. This endpoint is intended
to run only behind the org-control action ledger, after a human approves the
proposed `browser_write`.

## Network policy

The worker accepts only HTTP and HTTPS URLs without credentials. It resolves and
checks every initial, redirect, and subresource target before allowing the
request. Non-global targets, WebSockets, service workers, and downloads are
blocked. Page loads stay read-only (`GET`/`HEAD`); state-changing methods are
permitted only inside the write window opened for one approved action, and the
final URL is re-validated after the action runs.

DNS validation in an application process is defense in depth, not a replacement
for container-level egress controls. Agent Org now also routes browser contexts
through `egress-proxy`, which repeats public-target validation before outbound
sockets are opened. A host firewall would still be stronger, but the proxy is a
pragmatic second enforcement point for the local personal stack.

## Container

Build and run without publishing a host port:

```sh
docker build -t agent-org-browser-worker .
docker run --rm --init --shm-size=1g \
  --security-opt seccomp=seccomp_profile.json \
  --security-opt no-new-privileges \
  agent-org-browser-worker
```

`seccomp_profile.json` is the profile shipped with Playwright `v1.59.0`. The
worker image runs as `pwuser` so Chromium sandboxing is available for untrusted
pages.
