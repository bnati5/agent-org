# Agent Org Instructions

These instructions apply to the whole repository.

## Operating rules

- Prefer integration over custom framework code.
- Make minimal, high-confidence changes.
- Do not add paid cloud providers unless explicitly requested.
- Do not add secrets to git.
- Do not expose services publicly.
- Bind local services to `127.0.0.1` unless a reviewed access plan says otherwise.
- Write tests for every policy decision.
- Keep orchestration, policy, audit, and model gateway code separated.
- Avoid speculative features.
- Do not use em dashes in prose, comments, configuration, or commit messages.

## Phase boundary

Phase 0 Connect proves the control plane shape only:

- FastAPI accepts requests.
- A supervisor delegates to workers.
- Workers cannot talk directly to other workers.
- LiteLLM is the model gateway.
- Audit records are written.
- Tests pass offline with stub model behavior.

Do not add Telegram, Hermes, Langfuse, Vikunja, n8n, MCP server execution, OpenHands, cloud keys, money actions, browser automation, or autonomous external writes in Phase 0 Connect.

## Security defaults

- Store only `.env.example`, never `.env`.
- Treat LLM output as data unless deterministic policy allows an action.
- Do not store raw secrets, full prompts, API keys, tokens, or private files in audit logs.
- Audit logs use daily rotation under `runtime/audit/audit-YYYY-MM-DD.jsonl`.
- Audit retention is 30 days by default.
- Long-term memory writes are blocked unless approved.
- Knowledge artifact writes from workers become draft proposals.

## Review discipline

Before major implementation work, run focused research, security, and architecture review. Record useful findings in `docs/research-notes.md`.
