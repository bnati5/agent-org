# Operations

## Verify

Run the full Phase 0B verification from the repo root:

```powershell
cd C:\Projects\agent-org
.\scripts\verify.ps1
```

If PowerShell blocks local scripts:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

The script runs tests, scans tracked files, validates Docker Compose, starts the stack, verifies loopback-only ports, and runs API smoke checks.

## Start

```powershell
cd C:\Projects\agent-org
docker compose up -d --build
```

## Stop

```powershell
cd C:\Projects\agent-org
docker compose down
```

## Logs

```powershell
docker compose logs -f org-control
docker compose logs -f litellm
```

## Health

```powershell
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl http://127.0.0.1:4000/health/readiness
```

## Optional LiteLLM/Ollama smoke test

```powershell
.\scripts\smoke-litellm-ollama.ps1
```

This test skips cleanly if the configured Ollama model is not present.

## Recovery

If containers are unhealthy:

```powershell
docker compose ps
docker compose logs --tail=100 org-control
docker compose logs --tail=100 litellm
docker compose down
docker compose up -d --build
```

If Docker Desktop is not responding, start Docker Desktop and rerun `.\scripts\verify.ps1`.
