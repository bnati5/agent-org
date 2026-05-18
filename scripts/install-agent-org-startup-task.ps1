param(
    [switch]$RunAfterInstall
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$StartScript = Join-Path $RepoRoot "scripts\start-agent-org.ps1"
$TaskName = "Agent Org Startup"

if (-not (Test-Path $StartScript)) {
    throw "Startup script not found: $StartScript"
}

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$StartScript`"" `
    -WorkingDirectory $RepoRoot

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity
$trigger.Delay = "PT30S"

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 2) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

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
    -Description "Starts Agent Org Docker stack and WSL2 Hermes gateway at Windows logon." `
    -Force | Out-Null

Write-Host "Installed scheduled task: $TaskName"
Write-Host "Runs at logon for: $identity"
Write-Host "Secrets are not stored in the task. Existing .env and WSL2 ~/.hermes/.env are used."
Write-Host "Keep this repo writable only by your Windows user and Administrators. The task runs scripts from this repo."

if ($RunAfterInstall) {
    Write-Host "Running startup task now"
    Start-ScheduledTask -TaskName $TaskName
}
