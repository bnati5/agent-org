# Phase 1D Egress Proxy Hardening

Phase 1D adds an internal `egress-proxy` service between Playwright Chromium and
the public web.

## What Changed

- `browser-worker` still receives no tokens, repo mounts, private runtime files,
  Telegram tokens, model keys, or host browser profiles.
- `browser-worker` now sets `BROWSER_EGRESS_PROXY_SERVER=http://egress-proxy:8899`
  in Docker.
- Every Playwright context is created through one helper that preserves
  `accept_downloads=False`, `service_workers="block"`, and the proxy setting.
- `egress-proxy` is not published to the host.
- `egress-proxy` accepts HTTP proxy traffic only after resolving the target and
  proving every address is public.
- Default allowed ports are `80` and `443`.

## Blocked Targets

The proxy and browser-worker tests cover:

- `localhost`
- `127.0.0.1`
- RFC1918 private ranges
- CGNAT and unspecified IPs
- link-local and metadata IPs, including AWS and ECS-style metadata endpoints
- IPv6 loopback, link-local, ULA, and IPv4-mapped loopback forms
- `host.docker.internal`
- Compose service names such as `org-control`, `searxng`, `litellm`, and
  `browser-worker`
- non-web ports such as `25`, `8000`, `8080`, and `11434`

## Why This Is Enough For The Next Slice

This is not a general-purpose zero-trust network firewall. It is a practical
second enforcement point that runs outside the browser page context. The
browser-worker still validates the initial URL, redirects, subresources, and
final URL. The proxy repeats public-target validation before outbound sockets
are opened.

That is enough to start the opportunity-discovery department, which needs public
web reads, web search, and rendered extraction. It is not enough to run broad
authenticated account workflows without domain budgets, persistent automation
profiles, and action-level audit.

## Sources

- Playwright Python API documents `browser.new_context(proxy={...})` as a
  per-context proxy setting.
- MDN documents HTTP `CONNECT` tunneling and warns that CONNECT proxies should
  restrict safe targets and ports.
