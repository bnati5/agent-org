# Agent Org Phase 0 Connect

Phase 0 Connect is a local-first control plane prototype. It uses mature tools where possible and keeps custom code limited to policy, audit, and orchestration boundaries.

## What runs now

- `org-control`, a FastAPI service.
- A LangGraph supervisor pattern with one manager and two workers.
- A deterministic policy layer.
- Daily JSONL audit logs.
- LiteLLM as the model gateway.
- Offline stub model behavior for tests.

## What does not run yet

Hermes, Telegram, Langfuse, Vikunja, n8n, MCP servers, OpenHands, and DeepSeek are documented future integration targets. They are not active services in Phase 0 Connect.

## Setup

```powershell
cd C:\Projects\agent-org
copy .env.example .env
cd services\org-control
uv sync --extra dev
uv run pytest
```

## Run locally

```powershell
cd C:\Projects\agent-org\services\org-control
uv run uvicorn org_control.main:app --host 127.0.0.1 --port 8000 --reload
```

Then test:

```powershell
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/v1/models
```

## Docker

Docker Desktop must be running first.

```powershell
cd C:\Projects\agent-org
docker compose config
docker compose up -d --build
```

Create `.env` from `.env.example` first, then replace placeholder values before using Docker beyond local smoke testing.

All exposed ports bind to `127.0.0.1`.

## Example request

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/v1/org/request `
  -ContentType application/json `
  -Body '{"message":"Research a simple local agent control plan and produce implementation steps.","department":"phase0"}'
```
