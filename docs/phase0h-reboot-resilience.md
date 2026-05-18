# Phase 0H Reboot Resilience

Phase 0H proves Agent Org can recover after normal Windows restarts and report when the local stack is unhealthy.

No new platform service is added. This phase uses:

- Windows Task Scheduler for local startup and watchdog checks.
- Docker restart policies already in `docker-compose.yml`.
- WSL2 Hermes gateway for Telegram.
- Hermes cron for a six-hour health heartbeat.
- ntfy.sh for external watchdog push notifications.

## Source Checks

- Hermes cron supports recurring jobs, no-agent script jobs, and delivery to Telegram. See `https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/cron.md`.
- Hermes cron jobs are run by the gateway daemon, so the gateway must be running for heartbeat delivery.
- ntfy accepts simple HTTP POST notifications with title, priority, tags, and PowerShell examples. See `https://docs.ntfy.sh/publish/`.

## Install Or Refresh Startup

From the repo root:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
```

This installs the `Agent Org Startup` task. It starts Docker Desktop if needed, starts the Compose stack, then starts the WSL2 Hermes gateway through `tmux` or a background fallback.

## Install Hermes Heartbeat

The heartbeat is a Hermes no-agent cron job named `agent-org-heartbeat`. It runs every six hours and sends a small Telegram health summary. It does not call an LLM.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-heartbeat-cron.ps1
```

If `TELEGRAM_HOME_CHANNEL` is missing in WSL2 `~/.hermes/.env`, the installer derives it from the first numeric `TELEGRAM_ALLOWED_USERS` value. Token values are not printed.

Optional live trigger:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-heartbeat-cron.ps1 -RunNow
```

## Install External Watchdog

The watchdog is a Windows scheduled task named `Agent Org Watchdog`. It runs every 15 minutes and checks only the `org-control` health endpoint:

```text
http://127.0.0.1:8000/health
```

After three consecutive failures, it sends a free ntfy notification. The script stores state under `runtime/watchdog/`. The Hermes heartbeat covers the broader Telegram-side summary.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-watchdog-task.ps1 -RunNow
```

If `AGENT_ORG_NTFY_TOPIC` is blank, the installer generates a private random topic in local `.env`. It also writes the local subscription URL to:

```text
C:\Projects\agent-org\runtime\watchdog\ntfy-subscribe-url.txt
```

Open the ntfy app on your phone and subscribe to that URL.

The default ntfy server is public infrastructure. The random topic is private by obscurity, not by account-level authentication. Do not put secrets, tokens, customer data, or private messages in watchdog notifications.

## Remove Watchdog Or Heartbeat

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-watchdog-task.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-hermes-heartbeat-cron.ps1
```

## Verify

Run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
```

To also force the startup scheduled task to run before verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1 -RunStartupTask
```

Expected final line:

```text
Reboot resilience verification passed
```

## Reboot Test Procedure

1. Run the install commands above.
2. Confirm `verify-reboot-resilience.ps1` passes.
3. Restart Windows normally.
4. Log into Windows.
5. Wait 2 to 5 minutes for Docker Desktop, Compose, WSL2, and Hermes to settle.
6. Run:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
```

7. Send this from Telegram:

```text
/org run phase 0h reboot smoke test
```

8. Open Control Room:

```text
http://127.0.0.1:3000
```

9. Confirm the status panel is green and pending actions still load.

## Manual Steps Still Required After Reboot

- You must log into Windows. This is a user-level scheduled task, not a pre-login Windows service.
- Docker Desktop must be allowed to start.
- Telegram credentials must remain in WSL2 `~/.hermes/.env`.
- The Hermes gateway must keep using the same Telegram bot token. Do not run WSL2 and native Windows Hermes gateways against the same bot token at the same time.
- Your phone must be subscribed to the ntfy topic if you want external watchdog alerts.
- Keep `C:\Projects\agent-org` writable only by your Windows user and Administrators. The startup and watchdog tasks run repo scripts with execution policy bypass, so do not grant write access to other local users.

## Triage

If startup fails:

```powershell
Get-ScheduledTask -TaskName "Agent Org Startup"
Get-ScheduledTaskInfo -TaskName "Agent Org Startup"
Get-Content .\runtime\startup\startup.log -Tail 80
```

If watchdog alerts fire:

```powershell
docker compose ps
docker compose logs --tail=100 org-control
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
Get-Content .\runtime\watchdog\watchdog.log -Tail 80
```

If Hermes heartbeat does not arrive:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway status
hermes cron list
hermes cron run agent-org-heartbeat
```
