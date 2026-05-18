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

Hermes startup is best-effort after Docker and Control Room are healthy. If WSL2 or Hermes is broken, startup logs a warning and leaves the Docker stack running.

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
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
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

Watchdog logs are written to:

```text
C:\Projects\agent-org\runtime\watchdog\watchdog.log
```

## Watchdog And Heartbeat

Install the external ntfy watchdog and Hermes heartbeat:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-watchdog-task.ps1 -RunNow
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-heartbeat-cron.ps1
```

See [phase0h-reboot-resilience.md](phase0h-reboot-resilience.md).

## Remove

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-startup-task.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-watchdog-task.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-hermes-heartbeat-cron.ps1
```

## Limitations

- If Windows restarts and nobody logs in, this user-level task will not run.
- If Docker Desktop cannot start, the Docker services cannot start.
- If WSL2 or Hermes is broken, Telegram will not start, but the Docker stack can still start.
- Keep this repo writable only by your Windows user and Administrators. Scheduled tasks run scripts from this repo.
