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

Invoke-Step "Python tests" {
    Push-Location "services/org-control"
    try {
        uv run pytest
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

Invoke-Step "Tracked secret scan" {
    $tracked = git ls-files
    if ($tracked -contains ".env") {
        Fail ".env is tracked, remove it from git"
    }
    $secretRegex = "sk-[A-Za-z0-9_\-]{16,}|ghp_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}"
    foreach ($file in $tracked) {
        $fullPath = Join-Path $RepoRoot $file
        if (-not (Test-Path $fullPath)) {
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

Invoke-Step "Docker build and start" {
    docker compose up -d --build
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
        foreach ($publisher in @($service.Publishers)) {
            if ($publisher.URL -ne "127.0.0.1") {
                Fail "Service $($service.Service) publishes $($publisher.PublishedPort) on $($publisher.URL), expected 127.0.0.1"
            }
        }
    }
}

Invoke-Step "API smoke tests" {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
    if ($health.status -ne "ok") {
        Fail "Health check failed"
    }

    $models = Invoke-RestMethod -Uri "http://127.0.0.1:8000/v1/models" -TimeoutSec 5
    $modelIds = @($models | ForEach-Object { $_.id })
    foreach ($expected in @("agentorg-default", "agentorg-reason", "agentorg-code")) {
        if ($modelIds -notcontains $expected) {
            Fail "Missing model alias $expected"
        }
    }

    $body = @{
        message = "Research constraints and plan implementation steps."
        department = "phase0"
    } | ConvertTo-Json
    $response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/org/request" -ContentType "application/json" -Body $body -TimeoutSec 15
    if (-not $response.request_id -or @($response.workers).Count -lt 1) {
        Fail "Org request smoke test failed"
    }
}

Write-Host "Verification passed"
