param(
    [switch]$RunStartupTask,
    [switch]$SkipHermesHeartbeat
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$StartupTaskName = "Agent Org Startup"
$WatchdogTaskName = "Agent Org Watchdog"
$StartupScript = Join-Path $RepoRoot "scripts\start-agent-org.ps1"
$WatchdogScript = Join-Path $RepoRoot "scripts\watch-agent-org-health.ps1"
$EnvPath = Join-Path $RepoRoot ".env"

function Fail {
    param([string]$Message)
    throw $Message
}

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Script
    )
    Write-Host "==> $Name"
    & $Script
}

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path $EnvPath)) {
        return ""
    }
    $pattern = "^\s*$([regex]::Escape($Name))\s*=\s*(.*)\s*$"
    foreach ($line in Get-Content -Path $EnvPath) {
        if ($line -match $pattern) {
            return $matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return ""
}

function Convert-ToWslPath {
    param([string]$Path)
    $fullPath = (Resolve-Path $Path).Path
    if ($fullPath -match "^([A-Za-z]):\\(.*)$") {
        $drive = $matches[1].ToLowerInvariant()
        $rest = $matches[2] -replace "\\", "/"
        return "/mnt/$drive/$rest"
    }
    return $fullPath -replace "\\", "/"
}

function Wait-TaskFinished {
    param(
        [string]$TaskName,
        [int]$TimeoutSeconds
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
        if ($task.State -ne "Running") {
            return
        }
        Start-Sleep -Seconds 5
    }
    Fail "Timed out waiting for scheduled task to finish: $TaskName"
}

Invoke-Step "Startup task definition" {
    $task = Get-ScheduledTask -TaskName $StartupTaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Fail "Startup task is missing. Run scripts\install-agent-org-startup-task.ps1."
    }
    $action = @($task.Actions)[0]
    if ($action.Execute -ne "powershell.exe") {
        Fail "Startup task does not run PowerShell"
    }
    if ($action.Arguments -notlike "*scripts\start-agent-org.ps1*") {
        Fail "Startup task does not point at scripts\start-agent-org.ps1"
    }
    if (-not (Test-Path $StartupScript)) {
        Fail "Startup script missing: $StartupScript"
    }
    Write-Host "startup_task=present"
}

if ($RunStartupTask) {
    Invoke-Step "Startup task execution" {
        Start-ScheduledTask -TaskName $StartupTaskName
        Wait-TaskFinished -TaskName $StartupTaskName -TimeoutSeconds 420
        $info = Get-ScheduledTaskInfo -TaskName $StartupTaskName
        if ($info.LastTaskResult -ne 0) {
            Fail "Startup task returned LastTaskResult=$($info.LastTaskResult)"
        }
        Write-Host "startup_task_last_result=0"
    }
}

Invoke-Step "Docker services and loopback ports" {
    Push-Location $RepoRoot
    try {
        $services = docker compose ps --format json | ConvertFrom-Json
    }
    finally {
        Pop-Location
    }
    if ($null -eq $services) {
        Fail "No Docker Compose services found"
    }
    foreach ($service in @($services)) {
        if ($service.State -ne "running") {
            Fail "Service $($service.Service) is not running"
        }
        foreach ($publisher in @($service.Publishers)) {
            if ($publisher.URL -ne "127.0.0.1") {
                Fail "Service $($service.Service) publishes on $($publisher.URL), expected 127.0.0.1"
            }
        }
    }
    Write-Host "docker_services=running_loopback_only"
}

Invoke-Step "HTTP health" {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
    if ($health.status -ne "ok") {
        Fail "org-control health is not ok"
    }
    $ready = Invoke-RestMethod -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 5
    if ($ready.status -ne "ready") {
        Fail "org-control ready check failed"
    }
    $controlRoom = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000/" -TimeoutSec 5
    if ($controlRoom.StatusCode -ne 200) {
        Fail "Control Room did not return HTTP 200"
    }
    Write-Host "http_surfaces=ready"
}

Invoke-Step "Watchdog task" {
    $task = Get-ScheduledTask -TaskName $WatchdogTaskName -ErrorAction SilentlyContinue
    if (-not $task) {
        Fail "Watchdog task is missing. Run scripts\install-agent-org-watchdog-task.ps1."
    }
    $action = @($task.Actions)[0]
    if ($action.Execute -ne "powershell.exe") {
        Fail "Watchdog task does not run PowerShell"
    }
    if ($action.Arguments -notlike "*scripts\watch-agent-org-health.ps1*") {
        Fail "Watchdog task does not point at scripts\watch-agent-org-health.ps1"
    }
    if (-not (Test-Path $WatchdogScript)) {
        Fail "Watchdog script missing: $WatchdogScript"
    }
    $topic = Get-DotEnvValue "AGENT_ORG_NTFY_TOPIC"
    if (-not $topic) {
        Fail "AGENT_ORG_NTFY_TOPIC is missing from local .env"
    }
    Write-Host "watchdog_task=present"
    Write-Host "ntfy_topic=present"
}

Invoke-Step "Watchdog dry run" {
    & $WatchdogScript -DryRun
    if ($LASTEXITCODE -ne 0) {
        Fail "Watchdog dry run failed"
    }
    Write-Host "watchdog_dry_run=passed"
}

if (-not $SkipHermesHeartbeat) {
    Invoke-Step "Hermes heartbeat cron" {
        if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
            Fail "wsl.exe is not available"
        }

        $script = @'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
if command -v hermes >/dev/null 2>&1; then
  HERMES_CMD="$(command -v hermes)"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  HERMES_CMD="$HOME/.local/bin/hermes"
else
  echo "hermes=missing"
  exit 20
fi
test -x "$HOME/.hermes/scripts/agent-org-heartbeat.sh" || { echo "heartbeat_script=missing"; exit 21; }
if "$HERMES_CMD" cron list 2>/dev/null | grep -qi 'agent-org-heartbeat'; then
  echo "heartbeat_cron=present"
else
  echo "heartbeat_cron=missing"
  exit 22
fi
status_output="$("$HERMES_CMD" gateway status 2>/dev/null || true)"
if printf "%s\n" "$status_output" | grep -q "Gateway is running"; then
  echo "hermes_gateway=running"
else
  echo "hermes_gateway=not_running"
  exit 23
fi
'@
        $wslScript = ($script -replace "`r", "").TrimEnd() + "`n"
        $tempDir = Join-Path $RepoRoot "runtime\wsl"
        New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
        $tempScript = Join-Path $tempDir "verify-hermes-heartbeat.sh"
        $utf8NoBom = New-Object System.Text.UTF8Encoding $false
        [System.IO.File]::WriteAllText($tempScript, $wslScript, $utf8NoBom)
        $wslTempScript = Convert-ToWslPath $tempScript
        $output = wsl.exe bash $wslTempScript
        $exitCode = $LASTEXITCODE
        Remove-Item -Path $tempScript -Force -ErrorAction SilentlyContinue
        foreach ($line in $output) {
            if ($line -match "token|secret|password") {
                continue
            }
            Write-Host $line
        }
        if ($exitCode -ne 0) {
            Fail "Hermes heartbeat cron verification failed"
        }
    }
}

Write-Host "Reboot resilience verification passed"
