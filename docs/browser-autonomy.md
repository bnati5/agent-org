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

The worker uses Playwright Chromium and creates a fresh isolated browser context for each public read or extract. It blocks local, private, link-local, and reserved network targets. It also blocks downloads and returns bounded text, markdown, links, metadata, and screenshot data.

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

## Residual network risk

The app validates the initial URL, redirects, and subresources before browser requests run. Live verification blocks localhost, `host.docker.internal`, Compose service names, private IPs, and metadata IPs. That is useful defense in depth, but it is not the same as a container-level egress firewall. DNS rebinding remains a residual risk until Phase 1D adds a network proxy or firewall that enforces public-only egress outside the Python process.

## Next browser slices

1. Add container-level egress proxy hardening before wider browser-write or account workflows.
2. Add a dedicated persistent automation profile for opt-in authenticated workflows.
3. Add supervised `browser_write` operations with step budgets and per-workflow promotion.
4. Add account and messaging executors after their exact workflows are tested.

Do not point automation at the operator's everyday browser profile. Use a separate automation profile and log every external write.
