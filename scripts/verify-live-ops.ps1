[CmdletBinding()]
param(
    [switch]$RequireTelegramEnv,
    [switch]$RequireGatewayActive
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Script
    )
    Write-Host "==> $Name"
    & $Script
}

function Fail {
    param([string]$Message)
    throw $Message
}

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $resolved = Resolve-Path $WindowsPath
    $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
    $rest = $resolved.Path.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

function Quote-Bash {
    param([string]$Value)
    return "'" + $Value.Replace("'", "'\''") + "'"
}

function Write-LfFile {
    param(
        [string]$Path,
        [string]$Content
    )
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $normalized = $Content.Replace("`r`n", "`n").Replace("`r", "`n")
    if (-not $normalized.EndsWith("`n")) {
        $normalized = "$normalized`n"
    }
    [System.IO.File]::WriteAllText($Path, $normalized, $utf8NoBom)
}

function Invoke-WslScript {
    param([string]$Script)
    $tempFile = New-TemporaryFile
    try {
        Write-LfFile -Path $tempFile -Content $Script
        $wslPath = Convert-ToWslPath $tempFile
        $output = wsl.exe bash $wslPath
        $exitCode = $LASTEXITCODE
        return [pscustomobject]@{
            Output = @($output)
            ExitCode = $exitCode
        }
    }
    finally {
        Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-WslPython {
    param([string]$Code)
    $tempFile = New-TemporaryFile
    try {
        Write-LfFile -Path $tempFile -Content $Code
        $wslPath = Convert-ToWslPath $tempFile
        $output = wsl.exe bash -lc "python3 $(Quote-Bash $wslPath)"
        $exitCode = $LASTEXITCODE
        return [pscustomobject]@{
            Output = @($output)
            ExitCode = $exitCode
        }
    }
    finally {
        Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
    }
}

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path ".env")) {
        return ""
    }
    $escaped = [regex]::Escape($Name)
    $line = Get-Content ".env" | Where-Object { $_ -match "^$escaped=" } | Select-Object -First 1
    if (-not $line) {
        return ""
    }
    return ($line -replace "^$escaped=", "").Trim()
}

function Get-Sha256Hex {
    param([string]$Value)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hashBytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($Value))
        return (($hashBytes | ForEach-Object { $_.ToString("x2") }) -join "")
    }
    finally {
        $sha.Dispose()
    }
}

$GatewayToken = ""
$HumanApprovalToken = ""
$WslOrgControlUrl = ""
$PluginSmokeRequestId = ""

Invoke-Step "Protected token config" {
    if (-not (Test-Path ".env")) {
        Fail ".env is required for live ops. Run scripts\setup-org-control-token.ps1 first."
    }
    $script:GatewayToken = Get-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN"
    if ([string]::IsNullOrWhiteSpace($script:GatewayToken)) {
        Fail "ORG_CONTROL_GATEWAY_TOKEN is missing. Run scripts\setup-org-control-token.ps1 first."
    }
    Write-Host "ORG_CONTROL_GATEWAY_TOKEN: present"
    $script:HumanApprovalToken = Get-DotEnvValue "HUMAN_APPROVAL_TOKEN"
    if ([string]::IsNullOrWhiteSpace($script:HumanApprovalToken)) {
        Fail "HUMAN_APPROVAL_TOKEN is missing. Run scripts\setup-org-control-token.ps1 first."
    }
    Write-Host "HUMAN_APPROVAL_TOKEN: present"
}

Invoke-Step "Docker health and loopback bindings" {
    docker compose config *> $null
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $response = Invoke-RestMethod -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 2
            if ($response.status -eq "ready") {
                $ready = $true
                break
            }
        }
        catch {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $ready) {
        docker compose ps
        docker compose logs --tail=80 org-control
        Fail "org-control did not become ready"
    }

    $services = $null
    for ($i = 0; $i -lt 60; $i++) {
        $services = docker compose ps --format json | ConvertFrom-Json
        $unhealthy = @($services | Where-Object { $_.Health -and $_.Health -ne "healthy" })
        if (@($unhealthy).Count -eq 0) {
            break
        }
        Start-Sleep -Seconds 2
    }
    if ($null -eq $services) {
        Fail "No Docker Compose services returned. Run docker compose up -d --build first."
    }
    $expectedServices = @("org-control", "litellm", "browser-worker", "searxng", "control-room")
    foreach ($expected in $expectedServices) {
        $service = @($services | Where-Object { $_.Service -eq $expected }) | Select-Object -First 1
        if ($null -eq $service) {
            Fail "Docker service $expected is missing. Run docker compose up -d --build first."
        }
        if ($service.State -ne "running") {
            Fail "Docker service $expected is not running. Current state: $($service.State)"
        }
        if ($service.Health -and $service.Health -ne "healthy") {
            Fail "Docker service $expected is not healthy. Current health: $($service.Health)"
        }
    }
    foreach ($service in @($services)) {
        foreach ($publisher in @($service.Publishers)) {
            if ($null -eq $publisher -or [string]::IsNullOrWhiteSpace([string]$publisher.PublishedPort) -or [int]$publisher.PublishedPort -le 0) {
                continue
            }
            if ($publisher.URL -ne "127.0.0.1") {
                Fail "Service $($service.Service) publishes $($publisher.PublishedPort) on $($publisher.URL), expected 127.0.0.1"
            }
        }
    }
}

Invoke-Step "Protected API and audit visibility" {
    $headers = @{ "X-Agent-Org-Token" = $script:GatewayToken }
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/models" -TimeoutSec 5 | Out-Null
        Fail "Protected endpoint accepted a request without X-Agent-Org-Token"
    }
    catch {
        $statusCode = 0
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
            $statusCode = [int]$_.Exception.Response.StatusCode
        }
        if ($statusCode -ne 401) {
            Fail "Protected endpoint without token returned $statusCode, expected 401"
        }
    }

    try {
        $unauthBody = @{
            message = "Unauthorized live ops probe."
            department = "phase0"
            requester = "live_ops_verifier"
            source = "verify_live_ops"
        } | ConvertTo-Json
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/org/request" -ContentType "application/json" -Body $unauthBody -TimeoutSec 5 | Out-Null
        Fail "Protected org request accepted a request without X-Agent-Org-Token"
    }
    catch {
        $statusCode = 0
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
            $statusCode = [int]$_.Exception.Response.StatusCode
        }
        if ($statusCode -ne 401) {
            Fail "Protected org request without token returned $statusCode, expected 401"
        }
    }

    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
    if ($health.status -ne "ok") {
        Fail "Open /health endpoint did not return ok"
    }
    $ready = Invoke-RestMethod -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 5
    if ($ready.status -ne "ready") {
        Fail "Open /ready endpoint did not return ready"
    }

    $models = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/models" -Headers $headers -TimeoutSec 5
    $modelIds = @($models | ForEach-Object { $_.id })
    foreach ($expected in @("agentorg-default", "agentorg-reason", "agentorg-code")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias $expected"
        }
    }

    $body = @{
        message = "Run Phase 0D live ops verification."
        department = "phase0"
        requester = "user"
        source = "verify_live_ops"
    } | ConvertTo-Json
    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/org/request" -Headers $headers -ContentType "application/json" -Body $body -TimeoutSec 20
    if (-not $response.request_id) {
        Fail "Org request did not return request_id"
    }
    $audit = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/audit/$($response.request_id)" -Headers $headers -TimeoutSec 10
    if (-not $audit.records -or @($audit.records).Count -lt 1) {
        Fail "Audit query did not return records for request $($response.request_id)"
    }
    $eventTypes = @($audit.records | ForEach-Object { $_.event_type })
    if ($eventTypes -notcontains "request_received") {
        Fail "Audit records for $($response.request_id) do not include request_received"
    }
    Write-Host "Audit visible for request_id $($response.request_id)"
}

Invoke-Step "WSL2 reachability" {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        Fail "wsl.exe is not available"
    }
    $reachabilityScript = @'
set -euo pipefail
urls=("http://127.0.0.1:8000")
host="$(awk '/^nameserver / {print $2; exit}' /etc/resolv.conf 2>/dev/null || true)"
if [ -n "$host" ]; then
  urls+=("http://$host:8000")
fi
for url in "${urls[@]}"; do
  if curl -fsS "$url/health" >/dev/null 2>&1; then
    echo "$url"
    exit 0
  fi
done
exit 1
'@
    $result = Invoke-WslScript $reachabilityScript
    if ($result.ExitCode -ne 0) {
        Fail "WSL2 cannot reach org-control on 127.0.0.1 or the Windows host route"
    }
    $script:WslOrgControlUrl = $result.Output[0].Trim()
    Write-Host "WSL2 can reach org-control at $script:WslOrgControlUrl"
}

Invoke-Step "Hermes install and plugin" {
    $checkScript = @'
set -euo pipefail
if command -v hermes >/dev/null 2>&1; then
  echo "hermes=present"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  echo "hermes=present"
else
  echo "hermes=missing"
fi
if [ -f "$HOME/.hermes/plugins/agent-org-control/__init__.py" ]; then
  echo "plugin=present"
else
  echo "plugin=missing"
fi
if [ -f "$HOME/.hermes/plugins/agent-org-control/plugin.yaml" ]; then
  echo "plugin_yaml=present"
else
  echo "plugin_yaml=missing"
fi
'@
    $result = Invoke-WslScript $checkScript
    if ($result.ExitCode -ne 0) {
        Fail "WSL2 Hermes check failed"
    }
    foreach ($line in $result.Output) {
        Write-Host $line
    }
    if ($result.Output -notcontains "hermes=present") {
        Fail "Hermes is missing in WSL2"
    }
    if ($result.Output -notcontains "plugin=present") {
        Fail "agent-org-control plugin is missing in WSL2. Run scripts\install-hermes-agentorg-plugin.ps1"
    }
    if ($result.Output -notcontains "plugin_yaml=present") {
        Fail "agent-org-control plugin.yaml is missing in WSL2. Run scripts\install-hermes-agentorg-plugin.ps1"
    }

    $repoPluginPath = Join-Path $RepoRoot "integrations\hermes\plugins\agent-org-control\__init__.py"
    $repoPluginHash = (Get-FileHash -Algorithm SHA256 -Path $repoPluginPath).Hash.ToLowerInvariant()
    $installedHashResult = Invoke-WslScript 'set -euo pipefail; sha256sum "$HOME/.hermes/plugins/agent-org-control/__init__.py" | awk "{print \$1}"'
    if ($installedHashResult.ExitCode -ne 0 -or -not $installedHashResult.Output) {
        Fail "Could not hash installed Hermes plugin"
    }
    $installedPluginHash = $installedHashResult.Output[0].Trim().ToLowerInvariant()
    if ($installedPluginHash -ne $repoPluginHash) {
        Fail "Installed Hermes plugin does not match repo source. Run scripts\install-hermes-agentorg-plugin.ps1"
    }
    Write-Host "installed plugin matches repo source"
}

Invoke-Step "Hermes environment presence" {
    $envCheckPython = @'
from __future__ import annotations

import hashlib
import ipaddress
from urllib.parse import urlparse
from pathlib import Path

required = [
    "AGENT_ORG_CONTROL_URL",
    "AGENT_ORG_CONTROL_TOKEN",
    "AGENT_ORG_CONTROL_HUMAN_TOKEN",
]
optional = [
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ALLOWED_USERS",
]
path = Path.home() / ".hermes" / ".env"
if not path.exists():
    print("env_file=missing")
    raise SystemExit(0)
data = {}
for raw_line in path.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    data[key.strip()] = value.strip().strip("\"").strip("'")
print("env_file=present")
for key in required + optional:
    value = data.get(key, "").strip()
    print(f"{key}={'present' if value else 'missing'}")
token = data.get("AGENT_ORG_CONTROL_TOKEN", "").strip()
if token:
    print("AGENT_ORG_CONTROL_TOKEN_SHA256=" + hashlib.sha256(token.encode("utf-8")).hexdigest())
human_token = data.get("AGENT_ORG_CONTROL_HUMAN_TOKEN", "").strip()
if human_token:
    print("AGENT_ORG_CONTROL_HUMAN_TOKEN_SHA256=" + hashlib.sha256(human_token.encode("utf-8")).hexdigest())
url = data.get("AGENT_ORG_CONTROL_URL", "").strip()
if url:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    local = parsed.scheme == "http" and parsed.port == 8000 and host in {"127.0.0.1", "localhost"}
    if not local:
        try:
            local = parsed.scheme == "http" and parsed.port == 8000 and ipaddress.ip_address(host).is_private
        except ValueError:
            local = False
    print(f"AGENT_ORG_CONTROL_URL_LOCAL={'true' if local else 'false'}")
'@
    $result = Invoke-WslPython $envCheckPython
    if ($result.ExitCode -ne 0) {
        Fail "Hermes environment check failed"
    }
    foreach ($line in $result.Output) {
        if ($line -like "*SHA256=*") {
            continue
        }
        Write-Host $line
    }
    if ($result.Output -contains "env_file=missing") {
        Fail "WSL2 ~/.hermes/.env is missing"
    }
    foreach ($required in @("AGENT_ORG_CONTROL_URL", "AGENT_ORG_CONTROL_TOKEN")) {
        if ($result.Output -contains "$required=missing") {
            Fail "WSL2 ~/.hermes/.env is missing $required"
        }
    }
    $localHash = Get-Sha256Hex $script:GatewayToken
    $remoteHashLine = @($result.Output | Where-Object { $_ -like "AGENT_ORG_CONTROL_TOKEN_SHA256=*" }) | Select-Object -First 1
    if (-not $remoteHashLine) {
        Fail "Could not verify mirrored AGENT_ORG_CONTROL_TOKEN hash"
    }
    $remoteHash = ($remoteHashLine -replace "^AGENT_ORG_CONTROL_TOKEN_SHA256=", "").Trim()
    if ($remoteHash -ne $localHash) {
        Fail "WSL2 AGENT_ORG_CONTROL_TOKEN does not match local ORG_CONTROL_GATEWAY_TOKEN"
    }
    $localHumanHash = Get-Sha256Hex $script:HumanApprovalToken
    $remoteHumanHashLine = @($result.Output | Where-Object { $_ -like "AGENT_ORG_CONTROL_HUMAN_TOKEN_SHA256=*" }) | Select-Object -First 1
    if (-not $remoteHumanHashLine) {
        Fail "Could not verify mirrored AGENT_ORG_CONTROL_HUMAN_TOKEN hash"
    }
    $remoteHumanHash = ($remoteHumanHashLine -replace "^AGENT_ORG_CONTROL_HUMAN_TOKEN_SHA256=", "").Trim()
    if ($remoteHumanHash -ne $localHumanHash) {
        Fail "WSL2 AGENT_ORG_CONTROL_HUMAN_TOKEN does not match local HUMAN_APPROVAL_TOKEN"
    }
    if ($result.Output -contains "AGENT_ORG_CONTROL_URL_LOCAL=false") {
        Fail "WSL2 AGENT_ORG_CONTROL_URL must point to a local org-control endpoint"
    }
    if ($RequireTelegramEnv) {
        foreach ($required in @("TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USERS")) {
            if ($result.Output -contains "$required=missing") {
                Fail "WSL2 ~/.hermes/.env is missing $required"
            }
        }
        $allowedUsersCheck = Invoke-WslPython @'
from pathlib import Path

path = Path.home() / ".hermes" / ".env"
data = {}
for raw_line in path.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    data[key.strip()] = value.strip().strip("\"").strip("'")
allowed = data.get("TELEGRAM_ALLOWED_USERS", "")
values = [item.strip() for item in allowed.replace(";", ",").split(",") if item.strip()]
if not values or any(not item.isdigit() for item in values):
    print("TELEGRAM_ALLOWED_USERS_NUMERIC=false")
else:
    print("TELEGRAM_ALLOWED_USERS_NUMERIC=true")
'@
        if ($allowedUsersCheck.Output -contains "TELEGRAM_ALLOWED_USERS_NUMERIC=false") {
            Fail "TELEGRAM_ALLOWED_USERS must contain numeric user IDs only"
        }
    }
    elseif (($result.Output -contains "TELEGRAM_BOT_TOKEN=missing") -or ($result.Output -contains "TELEGRAM_ALLOWED_USERS=missing")) {
        Write-Host "Telegram env keys are missing, skipping live Telegram validation"
    }
}

Invoke-Step "Hermes plugin request path" {
    $pluginSmokePython = @'
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

env_path = Path.home() / ".hermes" / ".env"
for raw_line in env_path.read_text(encoding="utf-8").splitlines():
    line = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    os.environ.setdefault(key.strip(), value.strip().strip("\"").strip("'"))

plugin_path = Path.home() / ".hermes" / "plugins" / "agent-org-control" / "__init__.py"
spec = importlib.util.spec_from_file_location("agent_org_control_plugin", plugin_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
raw = module._handle_agentorg_request({
    "message": "Run Phase 0D Hermes plugin live ops verification.",
    "department": "phase0",
    "source": "verify_live_ops",
})
result = json.loads(raw)
if not result.get("success"):
    raise SystemExit("plugin request failed")
response = result.get("response") or {}
if not response.get("request_id"):
    raise SystemExit("plugin response missing request_id")
if response.get("handoffs"):
    raise SystemExit("plugin response exposed handoffs")
print(response["request_id"])
'@
    $result = Invoke-WslPython $pluginSmokePython
    if ($result.ExitCode -ne 0 -or -not $result.Output) {
        Fail "Hermes plugin request path failed"
    }
    $script:PluginSmokeRequestId = $result.Output[0].Trim()
    if ([string]::IsNullOrWhiteSpace($script:PluginSmokeRequestId)) {
        Fail "Hermes plugin request path did not return request_id"
    }
    $headers = @{ "X-Agent-Org-Token" = $script:GatewayToken }
    $audit = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/audit/$script:PluginSmokeRequestId" -Headers $headers -TimeoutSec 10
    if (-not $audit.records -or @($audit.records).Count -lt 1) {
        Fail "Hermes plugin request audit records missing for $script:PluginSmokeRequestId"
    }
    $sources = @($audit.records | ForEach-Object { $_.metadata.source })
    if ($sources -notcontains "verify_live_ops") {
        Fail "Hermes plugin audit records do not include source verify_live_ops"
    }
    Write-Host "Hermes plugin request path passed for request_id $script:PluginSmokeRequestId"
}

Invoke-Step "Hermes Telegram tool restrictions" {
    $configCheck = Invoke-WslPython @'
from __future__ import annotations

from pathlib import Path

path = Path.home() / ".hermes" / "config.yaml"
if not path.exists():
    print("hermes_config_found=false")
    raise SystemExit(0)

lines = path.read_text(encoding="utf-8").splitlines()

def block_for(key: str) -> list[str]:
    start = None
    for index, line in enumerate(lines):
        if line == f"{key}:":
            start = index + 1
            break
    if start is None:
        return []
    out = []
    for line in lines[start:]:
        if line and not line.startswith((" ", "\t")):
            break
        out.append(line)
    return out

def nested_list(block: list[str], nested_key: str) -> list[str]:
    start = None
    prefix = f"  {nested_key}:"
    for index, line in enumerate(block):
        if line == prefix:
            start = index + 1
            break
    if start is None:
        return []
    values = []
    for line in block[start:]:
        if line.startswith("  ") and not line.startswith("  -") and line.strip().endswith(":"):
            break
        stripped = line.strip()
        if stripped.startswith("- "):
            values.append(stripped[2:].strip())
    return values

platform_telegram = nested_list(block_for("platform_toolsets"), "telegram")
known_telegram = nested_list(block_for("known_plugin_toolsets"), "telegram")
restricted = platform_telegram == ["agent-org-control"] and (
    known_telegram in ([], ["agent-org-control"])
)
print("hermes_config_found=true")
print("platform_toolsets_telegram=" + ",".join(platform_telegram))
print("known_plugin_toolsets_telegram=" + ",".join(known_telegram))
print(f"hermes_telegram_restricted={'true' if restricted else 'false'}")
'@
    if ($configCheck.ExitCode -ne 0) {
        Fail "Hermes config restriction check failed"
    }
    foreach ($line in $configCheck.Output) {
        Write-Host $line
    }
    if ($configCheck.Output -contains "hermes_config_found=false") {
        Fail "Hermes config not found at WSL2 ~/.hermes/config.yaml"
    }
    if ($configCheck.Output -contains "hermes_telegram_restricted=false") {
        Fail "Hermes Telegram toolsets must be restricted to agent-org-control. Run scripts\harden-hermes-agentorg-config.ps1"
    }
}

Invoke-Step "Hermes gateway runtime status" {
    $serviceScript = @'
set -euo pipefail
pid1="$(ps -p 1 -o comm= 2>/dev/null || true)"
echo "pid1=$pid1"
enabled="$(systemctl --user is-enabled hermes-gateway 2>/dev/null || true)"
active="$(systemctl --user is-active hermes-gateway 2>/dev/null || true)"
echo "hermes_gateway_enabled=${enabled:-unknown}"
echo "hermes_gateway_active=${active:-unknown}"
status_output=""
if [ -x "$HOME/.hermes/hermes-agent/venv/bin/python" ] && [ -d "$HOME/.hermes/hermes-agent" ]; then
  status_output="$(cd "$HOME/.hermes/hermes-agent" && ./venv/bin/python -m hermes_cli.main gateway status 2>/dev/null || true)"
fi
if ! printf "%s\n" "$status_output" | grep -q "Gateway is running" && command -v hermes >/dev/null 2>&1; then
  status_output="$(hermes gateway status 2>/dev/null || true)"
fi
if ! printf "%s\n" "$status_output" | grep -q "Gateway is running" && [ -x "$HOME/.local/bin/hermes" ]; then
  status_output="$("$HOME/.local/bin/hermes" gateway status 2>/dev/null || true)"
fi
if printf "%s\n" "$status_output" | grep -q "Gateway is running"; then
  echo "hermes_gateway_manual_running=true"
else
  echo "hermes_gateway_manual_running=false"
fi
'@
    $result = Invoke-WslScript $serviceScript
    if ($result.ExitCode -ne 0) {
        Fail "Hermes gateway runtime status check failed"
    }
    foreach ($line in $result.Output) {
        Write-Host $line
    }
    $activeLine = @($result.Output | Where-Object { $_ -like "hermes_gateway_active=*" }) | Select-Object -First 1
    $activeValue = ($activeLine -replace "^hermes_gateway_active=", "").Trim()
    $manualLine = @($result.Output | Where-Object { $_ -like "hermes_gateway_manual_running=*" }) | Select-Object -First 1
    $manualValue = ($manualLine -replace "^hermes_gateway_manual_running=", "").Trim()
    $gatewayRunning = $activeValue -eq "active" -or $manualValue -eq "true"
    if ($RequireGatewayActive -and -not $gatewayRunning) {
        Fail "Hermes gateway is not running. In WSL2, run hermes gateway run in a persistent terminal, tmux, or screen, or install a working systemd service."
    }
    if (-not $RequireGatewayActive -and -not $gatewayRunning) {
        Write-Host "Hermes gateway is not active. Start it before live Telegram acceptance."
    }
    if ($RequireGatewayActive -and $manualValue -eq "true" -and $activeValue -ne "active") {
        Write-Host "Hermes gateway is running manually, which current Hermes recommends for WSL."
    }
}

Write-Host "Live ops verification passed"
