$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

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

function Assert-HttpStatus {
    param(
        [string]$Uri,
        [int]$ExpectedStatus
    )

    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Uri -TimeoutSec 10
        if ($response.StatusCode -ne $ExpectedStatus) {
            Fail "Expected HTTP $ExpectedStatus from $Uri but got $($response.StatusCode)"
        }
    }
    catch {
        $statusCode = $_.Exception.Response.StatusCode.value__
        if ($statusCode -ne $ExpectedStatus) {
            Fail "Expected HTTP $ExpectedStatus from $Uri but got $statusCode"
        }
    }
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
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/models" -TimeoutSec 5 | Out-Null
        Fail "Direct org-control models endpoint accepted a request without gateway token"
    }
    catch {
        if ($_.Exception.Response.StatusCode.value__ -ne 401) {
            Fail "Direct org-control models endpoint returned unexpected status"
        }
    }

    $models = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/models" -TimeoutSec 10
    $modelIds = @($models | ForEach-Object { $_.id })
    foreach ($expected in @("agentorg-default", "agentorg-reason", "agentorg-code")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias through Control Room proxy: $expected"
        }
    }

    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/v1/models" -ExpectedStatus 404
    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/v1/search" -ExpectedStatus 404
    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/not-allowlisted" -ExpectedStatus 404
    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/org/agent-message" -ExpectedStatus 404
    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/browser/extract" -ExpectedStatus 404
    Assert-HttpStatus -Uri "http://127.0.0.1:3000/api/maintenance/raw" -ExpectedStatus 404

    $fakeTokenQuery = "1234567890" + ":" + ("A" * 35)
    $blockedSearchBody = @{
        query = $fakeTokenQuery
    } | ConvertTo-Json
    try {
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/search" -ContentType "application/json" -Body $blockedSearchBody -TimeoutSec 10 | Out-Null
        Fail "Control Room search proxy accepted a secret-like query"
    }
    catch {
        if ($_.Exception.Response.StatusCode.value__ -ne 400) {
            Fail "Control Room search proxy returned unexpected status"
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

    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/org/request" -ContentType "application/json" -Body $requestBody -TimeoutSec 20
    if (-not $response.request_id -or $response.manager -ne "executive_manager") {
        Fail "Control Room org request did not return the executive manager"
    }
    if ($response.PSObject.Properties.Name -contains "handoffs" -and @($response.handoffs).Count -gt 0) {
        Fail "Control Room org request exposed privileged handoffs"
    }
    $workerNames = @($response.workers | ForEach-Object { $_.agent })
    foreach ($expectedWorker in @("research_worker", "planning_worker")) {
        if ($workerNames -notcontains $expectedWorker) {
            Fail "Control Room org request missing worker: $expectedWorker"
        }
    }

    $audit = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/audit/$($response.request_id)" -TimeoutSec 10
    $eventTypes = @($audit.records | ForEach-Object { $_.event_type })
    foreach ($expectedEvent in @("manager_handoff", "worker_return")) {
        if ($eventTypes -notcontains $expectedEvent) {
            Fail "Control Room org request audit missing event: $expectedEvent"
        }
    }
}

Invoke-Step "Control Room daily assistant path" {
    $dailyBody = @{
        task = "summarize and draft a concise reply"
        content = "Jordan asked whether I can review the note tomorrow. Draft a short yes."
        tone = "concise"
        source = "control_room_smoke"
    } | ConvertTo-Json

    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/daily/assist" -ContentType "application/json" -Body $dailyBody -TimeoutSec 20
    if (-not $response.request_id -or -not $response.action_id -or -not $response.summary -or -not $response.draft_reply) {
        Fail "Control Room daily assistant path did not return the expected draft result"
    }
    if (@($response.next_actions).Count -lt 1) {
        Fail "Control Room daily assistant path did not return next actions"
    }
}

Invoke-Step "Control Room maintenance path" {
    $review = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/maintenance/review" -ContentType "application/json" -Body "{}" -TimeoutSec 15
    if (-not $review.request_id -or -not $review.action_id -or -not $review.report_id) {
        Fail "Control Room maintenance review did not return report identifiers"
    }
    if (-not $review.summary -or @($review.checks).Count -lt 1) {
        Fail "Control Room maintenance review did not return checks"
    }

    $latest = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/maintenance/reports/latest" -TimeoutSec 10
    if (-not $latest.report -or $latest.report.report_id -ne $review.report_id) {
        Fail "Control Room latest maintenance report did not match the review"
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

    $action = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/actions/propose" -ContentType "application/json" -Body $actionBody -TimeoutSec 10
    if (-not $action.action_id -or $action.status -ne "proposed") {
        Fail "Control Room action proposal failed"
    }

    $approvalBody = @{
        actor = "human"
        reason = "control room smoke"
    } | ConvertTo-Json
    $approved = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/actions/$($action.action_id)/approve" -ContentType "application/json" -Body $approvalBody -TimeoutSec 10
    if ($approved.status -ne "approved") {
        Fail "Control Room action approval failed"
    }

    $execution = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:3000/api/actions/$($action.action_id)/execute" -ContentType "application/json" -Body '{"actor":"control_room"}' -TimeoutSec 10
    if ($execution.action.status -ne "executed" -or $execution.output.title -ne "Agent Org Local Test Page") {
        Fail "Control Room action execution failed"
    }

    Write-Host "Control Room approval path passed for action $($action.action_id.Substring(0, 8))"
}

Write-Host "Control Room smoke verification passed"
