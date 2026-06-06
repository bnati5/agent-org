# Phase 2B: Daily-Life Assistant MVP

Status: implemented

## What Shipped

Phase 2B adds a draft-only daily assistant for pasted text and public URLs.

- `POST /v1/daily/assist`
- `daily_assist` action type in the action ledger
- Four-worker daily-life department: context, reply, decision, and manager
- Control Room Daily Assistant panel
- Hermes `/org assist <task>` command
- Hermes `agentorg_assist` tool

The capability summarizes text, extracts key points, identifies open questions, suggests next actions, and drafts a reply the operator can copy manually.

## Boundaries

This slice does not connect Gmail, Calendar, SMS, Telegram sending, SMTP, IMAP, OAuth, or browser accounts. It does not send, post, buy, delete, subscribe, create accounts, or message people.

If a task asks for one of those actions, the assistant returns a draft and a reminder that execution is not available in this slice.

## Privacy Handling

Pasted content is processed as transient input:

- `org-control` writes pasted text to ignored `runtime/daily-inputs/`.
- The action payload stores only content length, URL list, tone, source, and a transient path.
- The executor reads the file and deletes it after success or failure.
- The executed action record removes the transient path before persistence.
- Audit records store bounded summaries only.

Secret-shaped content is rejected before processing. Common token, bearer, AWS, JWT, client secret, and database URL patterns are redacted at the shared audit boundary.

## Public URL Handling

The endpoint accepts up to three public `http` or `https` URLs. URLs are validated by the existing policy layer and extracted through the existing isolated browser worker. Private, localhost, link-local, reserved, metadata, credential-bearing, malformed, and non-web URLs remain blocked.

## Usage

Control Room:

1. Open `http://127.0.0.1:3000`.
2. Use the Daily Assistant panel.
3. Enter a task, optional pasted text, optional URLs, and a tone.
4. Review summary, draft reply, key points, next actions, and sources.

Telegram:

```text
/org assist summarize this and draft a concise reply
```

API:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/daily/assist `
  -Headers @{ "X-Agent-Org-Token" = "<token-if-configured>" } `
  -ContentType application/json `
  -Body '{"task":"summarize and draft a friendly reply","content":"Paste text here","tone":"friendly"}'
```

## Verification

Targeted tests:

```powershell
uv run --directory services/org-control --extra dev pytest tests/test_daily_assistant.py tests/test_hermes_plugin.py
```

Full verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

## Next Slice

Slice 2C is nightly maintenance plus self-improvement. It should run dependency and test audits, inspect failed actions, summarize drift, and open fix PRs when safe. It proposes changes, it never auto-merges.
