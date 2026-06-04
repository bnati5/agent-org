# browser-worker

Local-only FastAPI worker for bounded public-web reads with Playwright Chromium.
The worker creates a fresh browser context for every request and does not need a
published host port.

## API

- `GET /health`
- `POST /v1/browser/read` with `{"url":"https://www.iana.org/"}`
- Optional screenshot capture with `{"url":"https://www.iana.org/","include_screenshot":true}`

The read endpoint returns the final HTTP status code, final URL, page title, and
visible body text. String fields, screenshots, request count, and request
duration are bounded.

## Network policy

The worker accepts only HTTP and HTTPS URLs without credentials. It resolves and
checks every initial, redirect, and subresource target before allowing the
request. Non-global targets, non-read HTTP methods, WebSockets, service workers,
and downloads are blocked.

DNS validation in an application process is defense in depth, not a replacement
for container-level egress controls. Deployments that browse hostile pages
should also deny access to internal networks at the container or host firewall.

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
