# Browser Autonomy

Agent Org uses a separate local browser worker for public-web navigation and reading.

## Capability model

Public `http` and `https` reads are autonomous. The agent can visit public pages, extract visible text, extract rendered markdown, capture an optional bounded screenshot artifact, and return a bounded result without waiting for approval.

State-changing operations remain action-ledger entries:

- `browser_write`
- `account_create`
- `message_send`
- purchases, subscriptions, public posts, deletes, and financial operations

Those actions are not banned. They are promoted deliberately after an executor and policy budget exist for the workflow. Approval is used for high-impact actions, not for routine browsing.

## Runtime separation

`browser-worker` runs as its own Docker service and is reachable only from the internal Compose network. It does not receive the org-control gateway token or the human approval token.

The worker uses Playwright Chromium and creates a fresh isolated browser context for each public read or extract. Every context uses the internal `egress-proxy` service. The worker blocks local, private, link-local, and reserved network targets before navigation and before every routed browser request. The proxy repeats public-target validation before opening outbound sockets and denies non-web ports by default. Downloads, WebSockets, and service workers remain blocked.

This preserves broad public-web reach while reducing the damage from an untrusted page.

## Telegram usage

```text
/org browse https://www.iana.org/
/org extract https://www.iana.org/
```

Hermes can also use the `agentorg_browse` and `agentorg_extract` tools when handling a Telegram session.

## API usage

```http
POST /v1/browser/read
{
  "url": "https://www.iana.org/",
  "include_screenshot": false
}
```

The route creates an action-ledger record, auto-approves public reads, calls the internal browser worker, writes audit records, and returns `request_id`, `action_id`, `title`, `final_url`, `status_code`, `text`, `truncated`, and optional screenshot fields.

```http
POST /v1/browser/extract
{
  "url": "https://www.iana.org/",
  "include_screenshot": false
}
```

The route creates an action-ledger record, auto-approves public scrapes, calls the internal browser worker, optionally cleans markdown through `LLMClient`, writes audit records, and returns `request_id`, `action_id`, `title`, `final_url`, `status_code`, `markdown`, `text`, `links`, `metadata`, `model_used`, `truncated`, and optional screenshot fields.

## Egress proxy

Phase 1D adds `egress-proxy`, an internal HTTP proxy with no host-published port. Playwright contexts receive `proxy={"server":"http://egress-proxy:8899"}` from browser-worker settings. The proxy allows only public web targets on configured ports, `80` and `443` by default. It rejects localhost, private IPs, metadata IPs, Docker host bridge targets, Compose service names that resolve internally, and obvious non-web ports.

This is still not a full host firewall. It is a second runtime enforcement point that keeps account workflows from depending only on page-level request interception.

## Next browser slices

1. Add a dedicated persistent automation profile for opt-in authenticated workflows.
2. Add supervised browser sessions with step budgets and per-workflow promotion.
3. Add account and messaging executors after their exact workflows are tested.

Do not point automation at the operator's everyday browser profile. Use a separate automation profile and log every external write.
