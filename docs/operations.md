# Operations

## Verify

Run the full verification from the repo root:

```powershell
cd C:\Projects\agent-org
.\scripts\verify.ps1
```

If PowerShell blocks local scripts:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

The script runs tests, scans git-visible files, validates Docker Compose, starts the stack, verifies loopback-only ports, runs API smoke checks, and reports optional Hermes status. It requires `ORG_CONTROL_GATEWAY_TOKEN` in `.env` so protected endpoints are not accidentally left open during verification.

## Start

```powershell
cd C:\Projects\agent-org
docker compose up -d --build
```

## Start At Windows Logon

Install the local startup task:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-startup-task.ps1
```

See [startup-automation.md](startup-automation.md).

## Reboot Resilience And Watchdog

Install or refresh the local reboot-resilience pieces:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-startup-task.ps1 -RunAfterInstall
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-heartbeat-cron.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-watchdog-task.ps1 -RunNow
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
```

The watchdog uses ntfy. If no topic exists, the installer writes a private random topic to local `.env` and saves the phone subscription URL under `runtime\watchdog\ntfy-subscribe-url.txt`.

See [phase0h-reboot-resilience.md](phase0h-reboot-resilience.md).

## Nightly Maintenance

Run a local maintenance report:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-maintenance.ps1 -Mode Local -NoDockerSmoke
```

Install the nightly Windows scheduled task:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-agent-org-maintenance-task.ps1
```

Remove it:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\uninstall-agent-org-maintenance-task.ps1
```

The task name is `AgentOrgNightlyMaintenance` and the default run time is 3:30 AM local Windows time. Reports are stored under `runtime\maintenance\` and skill draft proposals under `runtime\skill-drafts\`.

Control Room shows the latest report and can trigger only the lightweight org-control review. It cannot run shell commands. GitHub Actions runs the repo-portable nightly workflow and opens issues for findings.

See [phase2c-nightly-maintenance.md](phase2c-nightly-maintenance.md).

## Stop

```powershell
cd C:\Projects\agent-org
docker compose down
```

## Logs

```powershell
docker compose logs -f org-control
docker compose logs -f litellm
docker compose logs -f control-room
docker compose logs -f searxng
```

Local maintenance reports:

```powershell
Get-Content .\runtime\maintenance\latest.md
Get-ChildItem .\runtime\skill-drafts
```

## Health

```powershell
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
curl http://127.0.0.1:4000/health/readiness
curl http://127.0.0.1:3000/
```

SearXNG has no published host port. Check it from inside Compose:

```powershell
docker compose exec -T searxng python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=5).read().decode())"
```

## Local Control Room

Start the Docker stack and open the localhost UI:

```powershell
cd C:\Projects\agent-org
docker compose up -d --build
Start-Process http://127.0.0.1:3000
```

Use Telegram for fast phone commands. Use the Control Room for dashboards, chat, action creation, approvals, repair hints, and audit inspection. The browser does not ask for tokens. The Control Room Docker proxy reads the local `.env` values for `ORG_CONTROL_GATEWAY_TOKEN` and `HUMAN_APPROVAL_TOKEN`. It injects the gateway token only for allowlisted `/api/...` routes and injects the human approval token only for the approve endpoint.

See [control-room.md](control-room.md).

Smoke test the Control Room page, API proxy, and approval path:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-control-room.ps1
```

Operator smoke path:

1. Open `http://127.0.0.1:3000`.
2. Send a short message from Talk to the org.
3. Create a `browser_read` local test page action.
4. Approve it, then execute it from Details.
5. Load the audit by request id.

Search smoke path:

```powershell
$token = (Get-Content .env | Where-Object { $_ -like 'ORG_CONTROL_GATEWAY_TOKEN=*' } | Select-Object -First 1) -replace '^ORG_CONTROL_GATEWAY_TOKEN=', ''
$body = @{ query = 'local AI agent tools GitHub'; limit = 3 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/v1/search' -Headers @{ 'X-Agent-Org-Token' = $token } -ContentType 'application/json' -Body $body
```

## Optional LiteLLM/Ollama smoke test

```powershell
.\scripts\smoke-litellm-ollama.ps1
```

This test skips cleanly if the configured Ollama model is not present.

## Optional Hermes smoke test

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-hermes-org-control.ps1
```

The smoke test verifies WSL2 can reach `org-control`, then imports the installed WSL2 plugin if present. It skips cleanly when the plugin is not installed.

## Hermes runtime check

Check WSL2 and native Windows Hermes without printing secrets:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-hermes-runtime.ps1
```

Require at least one Hermes install:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-hermes-runtime.ps1 -RequireAnyHermes
```

## Phase 0D live ops verification

Generate or mirror the protected token:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

Run live-ops verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\harden-hermes-agentorg-config.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
```

Require Telegram env keys and active Hermes gateway when doing live acceptance:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\configure-hermes-telegram-env.ps1 -RunVerification
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireTelegramEnv -RequireGatewayActive
```

See [phase0d-live-ops.md](phase0d-live-ops.md).

## Hermes gateway

Run these inside WSL2:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway setup
hermes gateway run
```

After the foreground gateway works:

```bash
hermes gateway install
hermes gateway start
hermes gateway status
journalctl --user -u hermes-gateway -f
```

Keep Telegram in polling mode for Phase 0C.

Native Windows beta fallback:

```powershell
$installer = "$env:TEMP\hermes-install.ps1"
Invoke-WebRequest -Uri https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.ps1 -OutFile $installer
notepad $installer
powershell -NoProfile -ExecutionPolicy Bypass -File $installer
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin-native.ps1
hermes gateway setup
hermes gateway run
```

Do not run WSL2 and native Windows gateways against the same Telegram bot token at the same time.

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

If Hermes is unhealthy:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway status
journalctl --user -u hermes-gateway --tail=100
hermes gateway stop
hermes gateway start
```

If `hermes doctor` fails while probing `gh`, check whether WSL is picking up the Windows GitHub CLI from the inherited Windows path. That warning does not block Phase 0C `/org` routing.

If WSL2 is the blocker, use the native Windows beta path above and keep the same `org-control` token in `%LOCALAPPDATA%\hermes\.env`.
