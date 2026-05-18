param(
    [string]$Topic = "",
    [string]$Server = "https://ntfy.sh",
    [switch]$RunNow
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$EnvPath = Join-Path $RepoRoot ".env"
$WatchScript = Join-Path $RepoRoot "scripts\watch-agent-org-health.ps1"
$TaskName = "Agent Org Watchdog"
$RuntimeDir = Join-Path $RepoRoot "runtime\watchdog"
$SubscribeFile = Join-Path $RuntimeDir "ntfy-subscribe-url.txt"
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

function New-RandomTopic {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    }
    finally {
        $rng.Dispose()
    }
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    return "agent-org-$token"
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

function Set-DotEnvValue {
    param(
        [string]$Name,
        [string]$Value
    )

    if (-not (Test-Path $EnvPath)) {
        Copy-Item -Path (Join-Path $RepoRoot ".env.example") -Destination $EnvPath
    }

    $lines = @(Get-Content -Path $EnvPath)
    $pattern = "^\s*$([regex]::Escape($Name))\s*="
    $updated = $false
    $next = foreach ($line in $lines) {
        if ($line -match $pattern) {
            "$Name=$Value"
            $updated = $true
        }
        else {
            $line
        }
    }
    if (-not $updated) {
        $next += "$Name=$Value"
    }
    Set-Content -Path $EnvPath -Value $next -Encoding UTF8
}

if (-not (Test-Path $WatchScript)) {
    throw "Watchdog script not found: $WatchScript"
}

$existingTopic = Get-DotEnvValue "AGENT_ORG_NTFY_TOPIC"
if ($Topic) {
    Set-DotEnvValue -Name "AGENT_ORG_NTFY_TOPIC" -Value $Topic
    $existingTopic = $Topic
}
elseif (-not $existingTopic) {
    $existingTopic = New-RandomTopic
    Set-DotEnvValue -Name "AGENT_ORG_NTFY_TOPIC" -Value $existingTopic
}

if (-not (Get-DotEnvValue "AGENT_ORG_NTFY_SERVER")) {
    Set-DotEnvValue -Name "AGENT_ORG_NTFY_SERVER" -Value $Server
}

$subscribeUrl = "$((Get-DotEnvValue "AGENT_ORG_NTFY_SERVER").TrimEnd('/'))/$existingTopic"
Set-Content -Path $SubscribeFile -Value $subscribeUrl -Encoding UTF8

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$WatchScript`"" `
    -WorkingDirectory $RepoRoot

$dailyTrigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).Date `
    -RepetitionInterval (New-TimeSpan -Minutes 15) `
    -RepetitionDuration (New-TimeSpan -Days 3650)

$logonTrigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$logonTrigger.Delay = "PT2M"

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 2) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2)

$principal = New-ScheduledTaskPrincipal `
    -UserId $identity `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger @($dailyTrigger, $logonTrigger) `
    -Settings $settings `
    -Principal $principal `
    -Description "Checks Agent Org health every 15 minutes and sends ntfy after repeated failures." `
    -Force | Out-Null

Write-Host "Installed scheduled task: $TaskName"
Write-Host "ntfy_topic=present"
Write-Host "subscribe_url_file=$SubscribeFile"
Write-Host "Open the ntfy app and subscribe to the URL stored in that local file."
Write-Host "Keep this repo writable only by your Windows user and Administrators. The task runs scripts from this repo."

if ($RunNow) {
    Write-Host "Running watchdog task now"
    Start-ScheduledTask -TaskName $TaskName
}
