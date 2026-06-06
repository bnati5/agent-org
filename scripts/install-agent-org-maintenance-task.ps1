param(
    [string]$At = "03:30",
    [switch]$RunNow
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$MaintenanceScript = Join-Path $RepoRoot "scripts\run-maintenance.ps1"
$TaskName = "AgentOrgNightlyMaintenance"

if (-not (Test-Path $MaintenanceScript)) {
    throw "Maintenance script not found: $MaintenanceScript"
}

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$time = [datetime]::ParseExact($At, "HH:mm", $null)
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$MaintenanceScript`" -Mode Local -NoDockerSmoke" `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -Daily -At $time
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 1 `
    -RestartInterval (New-TimeSpan -Minutes 10) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 120)

$principal = New-ScheduledTaskPrincipal `
    -UserId $identity `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Runs Agent Org nightly local maintenance at 3:30 AM by default." `
    -Force | Out-Null

Write-Host "Installed scheduled task: $TaskName"
Write-Host "maintenance_time=$At"
Write-Host "Token values were not printed."

if ($RunNow) {
    Write-Host "Running maintenance task now"
    Start-ScheduledTask -TaskName $TaskName
}
