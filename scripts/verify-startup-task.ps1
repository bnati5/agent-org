param(
    [switch]$SkipHermes
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$TaskName = "Agent Org Startup"

function Fail {
    param([string]$Message)
    throw $Message
}

Write-Host "==> Scheduled task"
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $task) {
    Fail "Scheduled task is missing. Run scripts\install-agent-org-startup-task.ps1."
}
Write-Host "task_state=$($task.State)"

$action = @($task.Actions)[0]
if ($action.Execute -ne "powershell.exe") {
    Fail "Scheduled task does not run PowerShell"
}
if ($action.Arguments -notlike "*scripts\start-agent-org.ps1*") {
    Fail "Scheduled task does not point at scripts\start-agent-org.ps1"
}
Write-Host "task_action=present"

Write-Host "==> Docker services"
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
Write-Host "docker_services=running"

Write-Host "==> HTTP surfaces"
$ready = Invoke-RestMethod -Uri "http://127.0.0.1:8000/ready" -TimeoutSec 5
if ($ready.status -ne "ready") {
    Fail "org-control is not ready"
}
$controlRoom = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000/" -TimeoutSec 5
if ($controlRoom.StatusCode -ne 200) {
    Fail "Control Room did not return HTTP 200"
}
Write-Host "http_surfaces=ready"

if ($SkipHermes) {
    Write-Host "==> Hermes gateway"
    Write-Host "hermes_gateway=skipped"
}
else {
    Write-Host "==> Hermes gateway"
    $hermesStatus = wsl.exe bash -lc 'export PATH="$HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"; hermes gateway status 2>&1'
    $hermesRunning = @($hermesStatus | Where-Object { $_ -like "*Gateway is running*" }).Count -gt 0
    if (-not $hermesRunning) {
        Fail "Hermes gateway is not running"
    }
    Write-Host "hermes_gateway=running"
}
Write-Host "Startup task verification passed"
