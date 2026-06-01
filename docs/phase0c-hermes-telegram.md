# Phase 0C Hermes And Telegram

Phase 0C connects Telegram to `org-control` through Hermes without making Hermes a second policy engine.

## Target Path

```text
Telegram
  -> Hermes gateway
  -> agent-org-control Hermes plugin
  -> org-control /v1/org/request
  -> supervisor
  -> LiteLLM
```

Only `/org <request>` is the controlled Telegram path. Free-form Hermes chat is not the organization control plane.

## Preconditions

- `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify.ps1` passes.
- Docker services are healthy and bound to `127.0.0.1`.
- `ORG_CONTROL_GATEWAY_TOKEN` is set in `.env` before live Hermes use.
- The active Hermes runtime can reach `http://127.0.0.1:8000`.
- Telegram bot token and numeric Telegram user ID are available locally.
- No cloud provider keys are configured.

## Configure org-control Token

Create or update `.env` from PowerShell without committing it:

```powershell
cd C:\Projects\agent-org
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$tokenBytes = [byte[]]::new(32)
$rng = [Security.Cryptography.RNGCryptoServiceProvider]::new()
try { $rng.GetBytes($tokenBytes) } finally { $rng.Dispose() }
$token = [Convert]::ToBase64String($tokenBytes)
$content = Get-Content .env
if ($content -match '^ORG_CONTROL_GATEWAY_TOKEN=') {
  $content = $content -replace '^ORG_CONTROL_GATEWAY_TOKEN=.*', "ORG_CONTROL_GATEWAY_TOKEN=$token"
} else {
  $content += "ORG_CONTROL_GATEWAY_TOKEN=$token"
}
Set-Content -Path .env -Value $content
docker compose up -d --build
```

Keep the generated value private. Do not paste it into chat or commit it.

## Pick The Hermes Runtime

WSL2 is the current verified runtime on this workstation. Current upstream docs also support native Windows Hermes as an early beta. Use native Windows when WSL2 path or browser bridging becomes the real blocker.

Do not run both gateways against the same Telegram bot token at the same time.

Check both runtimes:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check-hermes-runtime.ps1
```

## Install Hermes In WSL2

```powershell
wsl
```

Inside WSL2:

```bash
curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
source ~/.bashrc
hermes doctor
```

If the installer hangs from a noninteractive PowerShell-launched WSL shell, use the direct install path:

```bash
mkdir -p ~/.hermes
git clone --depth 1 --branch main https://github.com/NousResearch/hermes-agent.git ~/.hermes/hermes-agent
cd ~/.hermes/hermes-agent
~/.local/bin/uv sync --extra messaging --extra web --locked
ln -sfn ~/.hermes/hermes-agent/venv/bin/hermes ~/.local/bin/hermes
~/.local/bin/hermes --version
```

Configure Hermes with a local provider only. Use LiteLLM at `http://127.0.0.1:4000/v1` or Ollama at `http://127.0.0.1:11434/v1`.

## Configure Hermes Secrets

In WSL2, edit `~/.hermes/.env` locally. Do not store this file in git.

```text
AGENT_ORG_CONTROL_URL=http://127.0.0.1:8000
AGENT_ORG_CONTROL_TOKEN=<same value as ORG_CONTROL_GATEWAY_TOKEN>
AGENT_ORG_CONTROL_DEPARTMENT=phase0
AGENT_ORG_CONTROL_SOURCE=hermes_telegram
TELEGRAM_BOT_TOKEN=<from BotFather>
TELEGRAM_ALLOWED_USERS=<numeric Telegram user id>
```

Use numeric Telegram IDs only. Do not rely on Telegram usernames.

## Install The Plugin

From PowerShell:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin.ps1
```

The repo source remains authoritative. The script copies it to WSL2 under `~/.hermes/plugins/agent-org-control` and enables the plugin if Hermes is installed.

Link Hermes to the shared Agent Org memory directory once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\link-hermes-shared-memory.ps1
```

This makes Hermes and `org-control` use the same bounded `MEMORY.md` and `USER.md` files. See [shared-memory.md](shared-memory.md).

## Native Windows Beta Fallback

Install native Windows Hermes from PowerShell:

```powershell
$installer = "$env:TEMP\hermes-install.ps1"
Invoke-WebRequest -Uri https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.ps1 -OutFile $installer
notepad $installer
powershell -NoProfile -ExecutionPolicy Bypass -File $installer
```

Open a new terminal, then install the plugin:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-hermes-agentorg-plugin-native.ps1
```

Configure `%LOCALAPPDATA%\hermes\.env` locally:

```text
AGENT_ORG_CONTROL_URL=http://127.0.0.1:8000
AGENT_ORG_CONTROL_TOKEN=<same value as ORG_CONTROL_GATEWAY_TOKEN>
AGENT_ORG_CONTROL_DEPARTMENT=phase0
AGENT_ORG_CONTROL_SOURCE=hermes_telegram
TELEGRAM_BOT_TOKEN=<from BotFather>
TELEGRAM_ALLOWED_USERS=<numeric Telegram user id>
```

Native Windows is acceptable for this personal-use project, especially for Windows browser and desktop automation. Keep the same tool restriction posture until Phase 0E adds audited tool execution through `org-control`.

## Start Telegram Gateway

Inside WSL2:

```bash
hermes gateway setup
hermes gateway run
```

For an always-on local setup after the foreground gateway works:

```bash
hermes gateway install
hermes gateway start
hermes gateway status
```

Use polling mode. Do not configure Telegram webhooks or public HTTPS in Phase 0C.

## Smoke Test

From PowerShell:

```powershell
cd C:\Projects\agent-org
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\smoke-hermes-org-control.ps1
```

From Telegram, send:

```text
/org run phase 0c smoke test
```

Expected response:

- Includes `request_id`.
- Includes manager and worker summaries.
- Does not include handoff IDs.
- Does not include tokens or secrets.

Then verify audit from PowerShell, using the gateway token if one is set:

```powershell
$headers = @{ "X-Agent-Org-Token" = "<gateway token>" }
Invoke-RestMethod -Headers $headers -Uri "http://127.0.0.1:8000/v1/audit/<request_id>"
```

## Guardrails

- `/health` and `/ready` stay open.
- Protected `/v1` endpoints require `X-Agent-Org-Token` when configured.
- The Hermes plugin redacts handoffs from Telegram responses.
- The Hermes plugin blocks non-`agentorg_request` tool calls in Telegram contexts.
- Compose ports stay loopback-only.
- No Langfuse, Vikunja, n8n, MCP execution, OpenHands, cloud providers, or money actions.

## Known Local Notes

- Hermes is installed in WSL2 under `~/.hermes/hermes-agent`.
- The `agent-org-control` plugin is enabled.
- Hermes model config points at local LiteLLM on `http://127.0.0.1:4000/v1`.
- Telegram and CLI toolsets are restricted to `agent-org-control`.
- `hermes doctor` may hit a WSL `gh` permission error if it resolves the Windows GitHub CLI from the inherited Windows path. This does not block `/org`; install GitHub CLI inside WSL or remove the Windows `gh` path from WSL when GitHub checks matter.
