# Startup Automation

Agent Org can start without manual commands after Windows logon.

## What Starts

- Docker Desktop, if the Docker engine is not ready.
- The Docker Compose stack:
  - `org-control` on `127.0.0.1:8000`
  - LiteLLM on `127.0.0.1:4000`
  - Control Room on `127.0.0.1:3000`
- WSL2 Hermes gateway for Telegram.

This is a Windows logon task, not a pre-login Windows service. It starts after your Windows user logs in. That matches Docker Desktop and WSL2 best for this local personal setup.

## Install

From the repo root:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
```

The task stores no secrets. It uses the existing local `.env` and WSL2 `~/.hermes/.env` files.

## Verify

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-startup-task.ps1
```

Expected result:

```text
Startup task verification passed
```

## Logs

Startup logs are written to:

```text
C:\Projects\agent-org\runtime\startup\startup.log
```

Hermes gateway logs stay under WSL2 `~/.hermes/` when the fallback launcher is used.
The fallback launcher uses `tmux` when available and runs `hermes gateway run`, which matches the current Hermes WSL2 guidance.

## Remove

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-startup-task.ps1
```

## Limitations

- If Windows restarts and nobody logs in, this user-level task will not run.
- If Docker Desktop cannot start, the Docker services cannot start.
- If WSL2 or Hermes is broken, Telegram will not start, but the Docker stack can still start.
