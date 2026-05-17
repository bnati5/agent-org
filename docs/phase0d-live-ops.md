# Phase 0D Live Ops Closure

Phase 0D proves the local foundation works as an operator-controlled system. It does not add new services. WSL2 is the current verified Hermes runtime, and native Windows Hermes is an accepted beta fallback if WSL2 becomes the blocker.

## Goal

Live path:

```text
Telegram
  -> Hermes gateway in WSL2
  -> agent-org-control plugin
  -> org-control
  -> supervisor
  -> audit log
```

Only `/org <request>` is the organization control path.

## Preconditions

- Docker Desktop is running.
- WSL2 is available for the current verified path, or native Windows Hermes is installed as the fallback.
- Hermes is installed in the active runtime.
- The `agent-org-control` Hermes plugin is installed.
- Telegram bot token and numeric Telegram user ID are available locally for live acceptance.
- No public ports, webhooks, cloud providers, MCP execution, or money actions.

## Prepare Local Token

From PowerShell:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

The helper creates or reuses `ORG_CONTROL_GATEWAY_TOKEN` in `.env`, mirrors it into WSL2 `~/.hermes/.env` as `AGENT_ORG_CONTROL_TOKEN`, and never prints the token value.

To rotate the token:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -Rotate -MirrorToHermes
docker compose up -d --build
```

After rotation, restart Hermes gateway.

## Configure Telegram Secrets

Use the local helper from PowerShell. It prompts inside WSL2 with hidden input, validates numeric allowed user IDs, writes WSL2 `~/.hermes/.env`, and never prints credential values.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\configure-hermes-telegram-env.ps1 -RunVerification
```

Manual fallback: edit WSL2 `~/.hermes/.env`. Do not commit or paste this file.

```text
AGENT_ORG_CONTROL_URL=http://127.0.0.1:8000
AGENT_ORG_CONTROL_TOKEN=<mirrored by setup helper>
AGENT_ORG_CONTROL_DEPARTMENT=phase0
AGENT_ORG_CONTROL_SOURCE=hermes_telegram
TELEGRAM_BOT_TOKEN=<BotFather token>
TELEGRAM_ALLOWED_USERS=<numeric Telegram user id>
```

`TELEGRAM_ALLOWED_USERS` must be numeric. Do not use usernames.

## Verify Local Live Ops

Run baseline verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1
```

Restrict Hermes Telegram and CLI toolsets to `agent-org-control`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\harden-hermes-agentorg-config.ps1
```

Run the stricter live-ops verification:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
```

Require Telegram env keys:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireTelegramEnv
```

Require the Hermes gateway runtime to be active. In WSL2, current Hermes may report this as a manual gateway process instead of a user systemd service:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireGatewayActive
```

The live verifier checks:

- Docker services are running and healthy.
- Published ports bind only to `127.0.0.1`.
- Protected `/v1` endpoints reject unauthenticated requests.
- `/health` and `/ready` remain open.
- WSL2 can reach `org-control`.
- Hermes and the installed plugin are present.
- Installed plugin source matches the repo plugin.
- WSL2 token matches `.env` without printing either value.
- Hermes plugin can call `org-control`.
- Plugin-origin request has audit records.
- Hermes config has no obvious broad Telegram tool exposure.

## Start Hermes Gateway

Inside WSL2:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway setup
hermes gateway run
```

Current Hermes often recommends manual gateway mode for WSL2. For persistence across terminal closes, run it in `tmux` or `screen`:

```bash
export PATH="$HOME/.local/bin:$PATH"
tmux new -s hermes-gateway
hermes gateway run
```

Detach from tmux with `Ctrl+b`, then `d`. Reattach with:

```bash
tmux attach -t hermes-gateway
```

If user systemd works in your WSL2 session, install and start the user service:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway install
hermes gateway start
hermes gateway status
```

Use polling mode only. Do not configure Telegram webhooks.

Native Windows beta fallback:

```powershell
hermes gateway setup
hermes gateway run
```

Run `scripts\install-hermes-agentorg-plugin-native.ps1` first, and keep `%LOCALAPPDATA%\hermes\.env` private.

## Live Telegram Acceptance

From the allowed Telegram account, send:

```text
/org run phase 0d live ops smoke test
```

Expected response:

- Includes `request_id`.
- Includes `manager`.
- Includes worker summaries.
- Does not include handoff IDs.
- Does not include tokens or secrets.

Then verify audit:

```powershell
$headers = @{ "X-Agent-Org-Token" = "<gateway token from local .env>" }
Invoke-RestMethod -Headers $headers -Uri "http://127.0.0.1:8000/v1/audit/<request_id>"
```

## Restart Recovery Test

PowerShell:

```powershell
cd C:\Projects\agent-org
docker compose down
docker compose up -d --build
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1
```

WSL2:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway stop
hermes gateway start
hermes gateway status
```

For manual WSL2 gateway mode:

```bash
export PATH="$HOME/.local/bin:$PATH"
tmux kill-session -t hermes-gateway
tmux new -s hermes-gateway
hermes gateway run
```

Detach from tmux with `Ctrl+b`, then `d`.

PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-live-ops.ps1 -RequireGatewayActive
```

Send another `/org` Telegram request after the restart.

## Failure Triage

If protected endpoints do not return `401` without a token:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-org-control-token.ps1 -MirrorToHermes
docker compose up -d --build
```

If the installed plugin does not match repo source:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin.ps1
```

If Hermes Telegram toolsets are not restricted:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\harden-hermes-agentorg-config.ps1
```

If WSL2 cannot reach `org-control`, use the Windows host route shown by `scripts\smoke-hermes-org-control.ps1` and update `AGENT_ORG_CONTROL_URL` locally.

If Hermes gateway fails:

```bash
export PATH="$HOME/.local/bin:$PATH"
hermes gateway status
journalctl --user -u hermes-gateway --tail=100
hermes gateway stop
hermes gateway start
```

If Telegram does not respond, check:

- `TELEGRAM_BOT_TOKEN` is present.
- `TELEGRAM_ALLOWED_USERS` is numeric.
- Telegram gateway uses polling mode.
- Telegram toolsets are restricted to `agent-org-control`.
