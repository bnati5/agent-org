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

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path ".env")) {
        return ""
    }
    $line = Get-Content ".env" | Where-Object { $_ -like "$Name=*" } | Select-Object -First 1
    if (-not $line) {
        return ""
    }
    return ($line -replace "^$Name=", "").Trim()
}

Invoke-Step "Python tests" {
    Push-Location "services/org-control"
    try {
        uv run --extra dev pytest
    }
    finally {
        Pop-Location
    }
}

Invoke-Step "Browser worker tests" {
    Push-Location "services/browser-worker"
    try {
        uv run --extra dev pytest
    }
    finally {
        Pop-Location
    }
}

Invoke-Step "Egress proxy tests" {
    Push-Location "services/egress-proxy"
    try {
        uv run --frozen --extra dev pytest
    }
    finally {
        Pop-Location
    }
}

Invoke-Step "Deep research worker tests" {
    Push-Location "services/deep-research-worker"
    try {
        uv run --frozen --extra dev pytest
    }
    finally {
        Pop-Location
    }
}

Invoke-Step "Control Room frontend checks" {
    Push-Location "apps/control-room"
    try {
        npm ci
        npm audit --audit-level=high
        npm run build
    }
    finally {
        Pop-Location
    }
}

Invoke-Step "No em dash scan" {
    $emDash = [string][char]0x2014
    rg $emDash -n . --glob "!services/org-control/.venv/**" --glob "!runtime/**" --glob "!.git/**" | Out-String | ForEach-Object {
        if ($_ -and $_.Trim().Length -gt 0) {
            Fail "Em dash found:`n$_"
        }
    }
    if ($LASTEXITCODE -gt 1) {
        Fail "rg failed during em dash scan"
    }
}

Invoke-Step "Git file secret scan" {
    $gitFiles = git ls-files --cached --others --exclude-standard
    if ($gitFiles -contains ".env") {
        Fail ".env is tracked, remove it from git"
    }
    $secretRegex = "sk-[A-Za-z0-9_\-]{16,}|sk-ant-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|\b\d{6,}:[A-Za-z0-9_\-]{30,}\b|(?i:bearer\s+[A-Za-z0-9._\-]{30,})"
    foreach ($file in $gitFiles) {
        $fullPath = Join-Path $RepoRoot $file
        if (-not (Test-Path $fullPath -PathType Leaf)) {
            continue
        }
        $text = Get-Content -Raw -Path $fullPath
        if ($text -match $secretRegex) {
            Fail "Potential real secret found in tracked file: $file"
        }
    }
}

Invoke-Step "Docker compose config" {
    if (-not (Test-Path ".env")) {
        Fail ".env is required for Docker verification. Copy .env.example to .env and replace placeholders."
    }
    docker compose config *> $null
}

Invoke-Step "Stack ownership guard" {
    $existing = docker ps --all --filter "label=com.docker.compose.project=agent-org" --format "{{.ID}}" | Select-Object -First 1
    if ($existing) {
        $labels = docker inspect $existing --format '{{json .Config.Labels}}' | ConvertFrom-Json
        $ownerDir = ([string]$labels.'com.docker.compose.project.working_dir').TrimEnd('\')
        $hereDir = (Get-Location).Path.TrimEnd('\')
        if ($ownerDir -and ($ownerDir -ne $hereDir) -and ($env:AGENT_ORG_ALLOW_STACK_TAKEOVER -ne "1")) {
            Fail ("The agent-org stack is owned by $ownerDir but verification is running from $hereDir. " +
                "docker compose up from here would re-point the runtime bind mounts at this checkout and break " +
                "the running stack when this directory is cleaned. Run verification from the owning checkout, " +
                "or set AGENT_ORG_ALLOW_STACK_TAKEOVER=1 and recreate the stack from the canonical checkout afterwards.")
        }
    }
}

Invoke-Step "Docker build and start" {
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) {
        Fail "Docker compose build or start failed"
    }
}

Invoke-Step "Container health and port bindings" {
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

    $services = docker compose ps --format json | ConvertFrom-Json
    if ($null -eq $services) {
        Fail "No Docker Compose services returned"
    }
    foreach ($service in @($services)) {
        if ($null -eq $service.Publishers) {
            continue
        }
        foreach ($publisher in @($service.Publishers)) {
            if (-not $publisher.PublishedPort) {
                continue
            }
            if ($publisher.URL -ne "127.0.0.1") {
                Fail "Service $($service.Service) publishes $($publisher.PublishedPort) on $($publisher.URL), expected 127.0.0.1"
            }
        }
    }
}

Invoke-Step "API smoke tests" {
    $gatewayToken = Get-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN"
    if (-not $gatewayToken) {
        Fail "ORG_CONTROL_GATEWAY_TOKEN is missing. Run scripts\setup-org-control-token.ps1 or use .env.example placeholder for local smoke tests."
    }
    $humanApprovalToken = Get-DotEnvValue "HUMAN_APPROVAL_TOKEN"
    if (-not $humanApprovalToken) {
        Fail "HUMAN_APPROVAL_TOKEN is missing. Run scripts\setup-org-control-token.ps1 or use .env.example placeholder for local smoke tests."
    }
    $headers = @{}
    $headers["X-Agent-Org-Token"] = $gatewayToken
    $humanHeaders = @{}
    $humanHeaders["X-Agent-Org-Token"] = $gatewayToken
    $humanHeaders["X-Agent-Org-Human-Token"] = $humanApprovalToken

    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
    if ($health.status -ne "ok") {
        Fail "Health check failed"
    }

    $models = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/models" -Headers $headers -TimeoutSec 5
    $modelIds = @($models | ForEach-Object { $_.id })
    foreach ($expected in @("agentorg-default", "agentorg-reason", "agentorg-code")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias $expected"
        }
    }
    foreach ($expected in @("agentorg-uncensored", "agentorg-fast-router")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias $expected"
        }
    }

    docker compose exec -T browser-worker python -c "import json, urllib.request; payload=json.loads(urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=5).read().decode('utf-8')); assert payload.get('status') == 'ok'"
    if ($LASTEXITCODE -ne 0) {
        Fail "Browser worker health check failed"
    }
    docker compose exec -T egress-proxy python -c "import json, urllib.request; payload=json.loads(urllib.request.urlopen('http://127.0.0.1:8899/health', timeout=5).read().decode('utf-8')); assert payload.get('status') == 'ok'"
    if ($LASTEXITCODE -ne 0) {
        Fail "Egress proxy health check failed"
    }
    docker compose exec -T deep-research-worker python -c "import json, urllib.request; payload=json.loads(urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=5).read().decode('utf-8')); assert payload.get('status') == 'ok'"
    if ($LASTEXITCODE -ne 0) {
        Fail "Deep research worker health check failed"
    }
@'
import socket

BLOCKED = (
    "CONNECT localhost:443 HTTP/1.1\r\nHost: localhost:443\r\n\r\n",
    "CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n",
    "CONNECT 10.0.0.1:443 HTTP/1.1\r\nHost: 10.0.0.1:443\r\n\r\n",
    "CONNECT 169.254.169.254:80 HTTP/1.1\r\nHost: 169.254.169.254:80\r\n\r\n",
    "CONNECT org-control:8000 HTTP/1.1\r\nHost: org-control:8000\r\n\r\n",
    "CONNECT host.docker.internal:11434 HTTP/1.1\r\nHost: host.docker.internal:11434\r\n\r\n",
    "CONNECT example.com:25 HTTP/1.1\r\nHost: example.com:25\r\n\r\n",
)

for raw in BLOCKED:
    with socket.create_connection(("127.0.0.1", 8899), timeout=5) as sock:
        sock.sendall(raw.encode("ascii"))
        response = sock.recv(256)
    if b" 403 " not in response:
        raise SystemExit(f"egress proxy accepted blocked target: {raw!r}")
'@ | docker compose exec -T egress-proxy python -
    if ($LASTEXITCODE -ne 0) {
        Fail "Egress proxy blocked-target probe failed"
    }

    $blockedExtractTargets = @(
        "http://127.0.0.1:8000/ready",
        "http://localhost:8000/ready",
        "http://host.docker.internal:8000/ready",
        "http://org-control:8000/ready",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/"
    )
    foreach ($target in $blockedExtractTargets) {
        $extractBody = @{
            url = $target
        } | ConvertTo-Json
        try {
            Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/browser/extract" -Headers $headers -ContentType "application/json" -Body $extractBody -TimeoutSec 15 | Out-Null
            Fail "Browser extract accepted blocked target $target"
        }
        catch {
            $statusCode = $_.Exception.Response.StatusCode.value__
            if ($statusCode -ne 400 -and $statusCode -ne 502) {
                Fail "Browser extract returned unexpected status $statusCode for blocked target $target"
            }
        }
    }

    $memory = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/memory" -Headers $headers -TimeoutSec 5
    if ($memory.PSObject.Properties.Name -notcontains "entries") {
        Fail "Shared memory endpoint failed"
    }

    $fakeTokenQuery = "1234567890" + ":" + ("A" * 35)
    $blockedSearchBody = @{
        query = $fakeTokenQuery
    } | ConvertTo-Json
    try {
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/search" -Headers $headers -ContentType "application/json" -Body $blockedSearchBody -TimeoutSec 5 | Out-Null
        Fail "Search endpoint accepted a secret-like query"
    }
    catch {
        if ($_.Exception.Response.StatusCode.value__ -ne 400) {
            Fail "Search endpoint returned unexpected status for blocked query"
        }
    }

    $body = @{
        message = "Research constraints and plan implementation steps."
        department = "phase0"
    } | ConvertTo-Json
    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/org/request" -Headers $headers -ContentType "application/json" -Body $body -TimeoutSec 15
    if (-not $response.request_id -or @($response.workers).Count -lt 1) {
        Fail "Org request smoke test failed"
    }

    $maintenance = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/maintenance/review" -Headers $headers -ContentType "application/json" -Body "{}" -TimeoutSec 10
    if (-not $maintenance.report_id -or -not $maintenance.request_id -or @($maintenance.checks).Count -lt 1) {
        Fail "Maintenance review smoke test failed"
    }
    $latestMaintenance = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/maintenance/reports/latest" -Headers $headers -TimeoutSec 5
    if (-not $latestMaintenance.report -or $latestMaintenance.report.report_id -ne $maintenance.report_id) {
        Fail "Latest maintenance report smoke test failed"
    }

    $actionBody = @{
        request_id = $response.request_id
        proposer = "org_control"
        department = "phase0e"
        action_type = "browser_read"
        target = "agent-org://local-test-page"
        description = "Read the harmless Phase 0E local test page."
        risk = "low"
    } | ConvertTo-Json
    $action = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/actions/propose" -Headers $headers -ContentType "application/json" -Body $actionBody -TimeoutSec 5
    if (-not $action.action_id -or $action.status -ne "proposed") {
        Fail "Action proposal smoke test failed"
    }
    $approvalBody = @{
        actor = "human"
        reason = "verify smoke"
    } | ConvertTo-Json
    $approved = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/actions/$($action.action_id)/approve" -Headers $humanHeaders -ContentType "application/json" -Body $approvalBody -TimeoutSec 5
    if ($approved.status -ne "approved") {
        Fail "Action approval smoke test failed"
    }
    $execution = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/actions/$($action.action_id)/execute" -Headers $headers -ContentType "application/json" -Body '{"actor":"org_control"}' -TimeoutSec 5
    if ($execution.action.status -ne "executed" -or $execution.output.title -ne "Agent Org Local Test Page") {
        Fail "Action execution smoke test failed"
    }
}

Invoke-Step "Phase 0C Hermes status" {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        Write-Host "WSL2 not available, skipping Hermes status"
        return
    }

    wsl.exe bash -lc 'command -v hermes >/dev/null 2>&1 || test -x "$HOME/.local/bin/hermes"'
    if ($LASTEXITCODE -eq 0) {
        Write-Host "Hermes is installed in WSL2"
    }
    else {
        Write-Host "Hermes is not installed in WSL2, skipping live Hermes checks"
    }

    $pluginStatus = wsl.exe bash -lc 'test -f "$HOME/.hermes/plugins/agent-org-control/__init__.py" && echo present || echo missing'
    Write-Host "agent-org-control WSL2 plugin: $($pluginStatus.Trim())"
}

Write-Host "Verification passed"
