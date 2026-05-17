# Phase 0 Connect

## Setup

```powershell
cd C:\Projects\agent-org
copy .env.example .env
cd services\org-control
uv sync --extra dev
uv run --extra dev pytest
```

## Run without Docker

```powershell
cd C:\Projects\agent-org\services\org-control
uv run uvicorn org_control.main:app --host 127.0.0.1 --port 8000 --reload
```

## Run with Docker

Docker Desktop must be running.

```powershell
cd C:\Projects\agent-org
copy .env.example .env
docker compose config
docker compose up -d --build
```

Replace placeholder values in `.env` before using Docker beyond local smoke testing.

## Verify

```powershell
.\scripts\verify.ps1
```

See `docs/operations.md` for logs, recovery, and optional live Ollama checks.

## Expected result

- `/health` returns `ok`.
- `/v1/models` returns `agentorg-default`, `agentorg-reason`, and `agentorg-code`.
- `/v1/org/request` returns a `request_id`, worker outputs, policy decisions, and a final response.
- `/v1/audit/{request_id}` returns JSONL-backed audit records.
- `/v1/actions/propose` stores action proposals in the Phase 0E action ledger.

## Known limitations

- Stub model mode is the default.
- Ollama and LiteLLM integration are configured but not required for tests.
- No public access is configured.
- No cloud provider is configured.
- Only the harmless `agent-org://local-test-page` action executor runs.
