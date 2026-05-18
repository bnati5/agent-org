param(
    [string]$HealthUri = "http://127.0.0.1:8000/health",
    [int]$FailureThreshold = 3,
    [int]$AlertCooldownMinutes = 60,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$EnvPath = Join-Path $RepoRoot ".env"
$StateDir = Join-Path $RepoRoot "runtime\watchdog"
$StateFile = Join-Path $StateDir "health-state.json"
$LogFile = Join-Path $StateDir "watchdog.log"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

function Write-WatchdogLog {
    param([string]$Message)
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$timestamp] $Message"
    Add-Content -Path $LogFile -Value $line
    Write-Host $line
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

function Read-WatchdogState {
    if (-not (Test-Path $StateFile)) {
        return [pscustomobject]@{
            consecutive_failures = 0
            last_ok_at = $null
            last_failure_at = $null
            last_alert_at = $null
        }
    }
    try {
        return Get-Content -Raw -Path $StateFile | ConvertFrom-Json
    }
    catch {
        return [pscustomobject]@{
            consecutive_failures = 0
            last_ok_at = $null
            last_failure_at = $null
            last_alert_at = $null
        }
    }
}

function Write-WatchdogState {
    param([object]$State)
    $State | ConvertTo-Json -Depth 5 | Set-Content -Path $StateFile -Encoding UTF8
}

function Test-ShouldSendAlert {
    param([object]$State)
    if ([int]$State.consecutive_failures -lt $FailureThreshold) {
        return $false
    }
    if (-not $State.last_alert_at) {
        return $true
    }
    try {
        $lastAlert = [datetime]$State.last_alert_at
    }
    catch {
        return $true
    }
    return ((Get-Date) - $lastAlert).TotalMinutes -ge $AlertCooldownMinutes
}

function Send-NtfyAlert {
    param([string]$Message)

    $topic = Get-DotEnvValue "AGENT_ORG_NTFY_TOPIC"
    if (-not $topic) {
        Write-WatchdogLog "ntfy topic missing, alert not sent"
        return $false
    }

    $server = Get-DotEnvValue "AGENT_ORG_NTFY_SERVER"
    if (-not $server) {
        $server = "https://ntfy.sh"
    }
    $uri = "$($server.TrimEnd('/'))/$topic"

    if ($DryRun) {
        Write-WatchdogLog "dry_run ntfy alert suppressed"
        return $true
    }

    $headers = @{
        Title = "Agent Org health alert"
        Priority = "high"
        Tags = "warning,computer"
        Cache = "no"
    }
    Invoke-RestMethod -Method Post -Uri $uri -Headers $headers -ContentType "text/plain" -Body $Message -TimeoutSec 10 | Out-Null
    Write-WatchdogLog "ntfy alert sent"
    return $true
}

$state = Read-WatchdogState
$now = (Get-Date).ToString("o")

try {
    $health = Invoke-RestMethod -Uri $HealthUri -TimeoutSec 5
    if ($health.status -ne "ok") {
        throw "health status was $($health.status)"
    }
    $state.consecutive_failures = 0
    $state.last_ok_at = $now
    Write-WatchdogState $state
    Write-WatchdogLog "health ok"
    exit 0
}
catch {
    $state.consecutive_failures = [int]$state.consecutive_failures + 1
    $state.last_failure_at = $now
    $reason = $_.Exception.Message
    Write-WatchdogLog "health failed count=$($state.consecutive_failures) reason=$reason"

    if (Test-ShouldSendAlert $state) {
        $message = @"
Agent Org health check failed.

URI: $HealthUri
Consecutive failures: $($state.consecutive_failures)
Last error: $reason
Time: $now

Run from C:\Projects\agent-org:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-reboot-resilience.ps1
"@
        if (Send-NtfyAlert -Message $message) {
            $state.last_alert_at = $now
        }
    }

    Write-WatchdogState $state
    exit 0
}
