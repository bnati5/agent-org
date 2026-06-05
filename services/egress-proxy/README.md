# egress-proxy

Internal HTTP proxy for Agent Org browser traffic.

The browser worker uses this proxy through Playwright context proxy settings.
The proxy is not published to the host. It accepts public web egress only and
rejects localhost, private networks, metadata IPs, Compose service names that
resolve internally, and non-web ports.

## API

The service is a normal HTTP proxy, not a FastAPI app.

- `GET /health` returns `{"status":"ok","service":"egress-proxy"}`.
- `CONNECT host:443 HTTP/1.1` tunnels HTTPS only after target validation.
- Absolute-form HTTP requests such as `GET http://example.com/ HTTP/1.1`
  are forwarded only after target validation.

Default allowed ports are `80` and `443`. Override with
`EGRESS_PROXY_ALLOWED_PORTS` only when a workflow has a concrete need.

## Why this exists

The browser worker already validates the initial URL, redirects, and page
subresources. That is useful, but a separate proxy gives us a second enforcement
point outside the Playwright page process. Phase 1D still is not a perfect
network firewall, but it reduces DNS-rebinding and accidental internal-network
reachability before account workflows are allowed.
