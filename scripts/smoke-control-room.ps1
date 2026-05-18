$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

function Fail {
    param([string]$Message)
    throw $Message
}

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path ".env")) {
        Fail ".env is required for Control Room smoke verification"
    }
    $line = Get-Content ".env" | Where-Object { $_ -like "$Name=*" } | Select-Object -First 1
    if (-not $line) {
        Fail "$Name is missing from .env"
    }
    return ($line -replace "^$Name=", "").Trim()
}

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Script
    )
    Write-Host "==> $Name"
    & $Script
}

$GatewayToken = Get-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN"
$HumanToken = Get-DotEnvValue "HUMAN_APPROVAL_TOKEN"
$GatewayHeaders = @{ "X-Agent-Org-Token" = $GatewayToken }
$HumanHeaders = @{
    "X-Agent-Org-Token" = $GatewayToken
    "X-Agent-Org-Human-Token" = $HumanToken
}

Invoke-Step "Control Room page" {
    $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:3000/" -TimeoutSec 10
    if ($response.StatusCode -ne 200) {
        Fail "Control Room did not return HTTP 200"
    }
    $csp = $response.Headers["Content-Security-Policy"]
    if (-not $csp -or $csp -notlike "*default-src 'self'*" -or $csp -notlike "*connect-src 'self'*") {
        Fail "Control Room CSP header is missing or too loose"
    }
}

Invoke-Step "Control Room API proxy" {
    $models = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/v1/models" -Headers $GatewayHeaders -TimeoutSec 10
    $modelIds = @($models | ForEach-Object { $_.id })
    foreach ($expected in @("agentorg-default", "agentorg-reason", "agentorg-code")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias through Control Room proxy: $expected"
        }
    }
}

Invoke-Step "Control Room org request path" {
    $requestBody = @{
        requester = "user"
        department = "phase0"
        source = "control_room_smoke"
        message = "Run Control Room smoke test."
    } | ConvertTo-Json

    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/v1/org/request" -Headers $GatewayHeaders -ContentType "application/json" -Body $requestBody -TimeoutSec 20
    if (-not $response.request_id -or $response.manager -ne "executive_manager") {
        Fail "Control Room org request did not return the executive manager"
    }
    $workerNames = @($response.workers | ForEach-Object { $_.agent })
    foreach ($expectedWorker in @("research_worker", "planning_worker")) {
        if ($workerNames -notcontains $expectedWorker) {
            Fail "Control Room org request missing worker: $expectedWorker"
        }
    }

    $audit = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/v1/audit/$($response.request_id)" -Headers $GatewayHeaders -TimeoutSec 10
    $eventTypes = @($audit.records | ForEach-Object { $_.event_type })
    foreach ($expectedEvent in @("manager_handoff", "worker_return")) {
        if ($eventTypes -notcontains $expectedEvent) {
            Fail "Control Room org request audit missing event: $expectedEvent"
        }
    }
}

Invoke-Step "Control Room approval path" {
    $actionBody = @{
        proposer = "control_room"
        department = "phase0"
        action_type = "browser_read"
        target = "agent-org://local-test-page"
        description = "Control Room smoke test."
        risk = "low"
    } | ConvertTo-Json

    $action = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/v1/actions/propose" -Headers $GatewayHeaders -ContentType "application/json" -Body $actionBody -TimeoutSec 10
    if (-not $action.action_id -or $action.status -ne "proposed") {
        Fail "Control Room action proposal failed"
    }

    $approvalBody = @{
        actor = "human"
        reason = "control room smoke"
    } | ConvertTo-Json
    $approved = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/v1/actions/$($action.action_id)/approve" -Headers $HumanHeaders -ContentType "application/json" -Body $approvalBody -TimeoutSec 10
    if ($approved.status -ne "approved") {
        Fail "Control Room action approval failed"
    }

    $execution = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/v1/actions/$($action.action_id)/execute" -Headers $GatewayHeaders -ContentType "application/json" -Body '{"actor":"control_room"}' -TimeoutSec 10
    if ($execution.action.status -ne "executed" -or $execution.output.title -ne "Agent Org Local Test Page") {
        Fail "Control Room action execution failed"
    }

    Write-Host "Control Room approval path passed for action $($action.action_id.Substring(0, 8))"
}

Write-Host "Control Room smoke verification passed"
