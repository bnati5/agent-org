param(
    [ValidateSet("Local", "Ci")]
    [string]$Mode = "Local",
    [string]$OutputDir = "",
    [switch]$NoDockerSmoke,
    [switch]$NoPost,
    [switch]$FailOnFinding
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$EnvPath = Join-Path $RepoRoot ".env"
if (-not $OutputDir) {
    $OutputDir = Join-Path $RepoRoot "runtime\maintenance"
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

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

function New-Check {
    param(
        [string]$Name,
        [scriptblock]$Body
    )
    $started = Get-Date
    try {
        & $Body | Out-Null
        $status = "passed"
        $summary = "check passed"
    }
    catch {
        $status = "failed"
        $summary = $_.Exception.Message
    }
    $elapsed = [int]((Get-Date) - $started).TotalMilliseconds
    return [pscustomobject]@{
        name = $Name
        status = $status
        summary = ($summary -replace "\s+", " ").Substring(0, [Math]::Min(650, ($summary -replace "\s+", " ").Length))
        duration_ms = $elapsed
    }
}

function Invoke-Native {
    param(
        [string]$File,
        [string[]]$CommandArgs,
        [string]$WorkingDirectory = $RepoRoot
    )
    Push-Location $WorkingDirectory
    try {
        $global:LASTEXITCODE = 0
        & $File @CommandArgs | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "$File exited with code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Test-NoEmDash {
    $needle = [string][char]0x2014
    $tracked = git -C $RepoRoot ls-files
    foreach ($path in $tracked) {
        $full = Join-Path $RepoRoot $path
        if (-not (Test-Path $full)) {
            continue
        }
        try {
            $text = Get-Content -Raw -Path $full -ErrorAction Stop
        }
        catch {
            continue
        }
        if ($text.Contains($needle)) {
            throw "em dash found in $path"
        }
    }
}

function Test-NoTrackedSecrets {
    $patterns = @(
        "sk-[A-Za-z0-9_\-]{16,}",
        "\b\d{6,}:[A-Za-z0-9_\-]{30,}\b",
        "\bAKIA[0-9A-Z]{16}\b",
        "\bgithub_pat_[A-Za-z0-9_]{20,}\b",
        "\bghp_[A-Za-z0-9_]{20,}\b",
        "(?i)\bbearer\s+[A-Za-z0-9._\-]{30,}\b"
    )
    $tracked = git -C $RepoRoot ls-files
    foreach ($path in $tracked) {
        if ($path -match "(\.md$|\.txt$|\.ps1$|\.py$|\.ts$|\.tsx$|\.json$|\.yml$|\.yaml$|\.env\.example$|\.conf$)") {
            $full = Join-Path $RepoRoot $path
            if (-not (Test-Path $full)) {
                continue
            }
            $text = Get-Content -Raw -Path $full -ErrorAction SilentlyContinue
            foreach ($pattern in $patterns) {
                if ($text -match $pattern) {
                    throw "secret-shaped text found in tracked file $path"
                }
            }
        }
    }
}

function Test-PythonDependencyAudit {
    $auditDir = Join-Path $OutputDir "audits"
    New-Item -ItemType Directory -Force -Path $auditDir | Out-Null
    $auditLog = Join-Path $auditDir "pip-audit.txt"
    $failed = @()
    Set-Content -Path $auditLog -Value "Python dependency audit" -Encoding UTF8
    foreach ($service in @("org-control", "browser-worker", "egress-proxy", "deep-research-worker")) {
        $serviceDir = Join-Path $RepoRoot "services\$service"
        $requirements = Join-Path $auditDir "$service-requirements.txt"
        Add-Content -Path $auditLog -Value "## $service" -Encoding UTF8
        try {
            Invoke-Native -File "uv" -CommandArgs @("export", "--format", "requirements.txt", "--all-extras", "--no-hashes", "--no-emit-project", "--no-emit-local", "--output-file", $requirements) -WorkingDirectory $serviceDir
            & uvx pip-audit -r $requirements | Add-Content -Path $auditLog -Encoding UTF8
            if ($LASTEXITCODE -ne 0) {
                throw "pip-audit failed"
            }
        }
        catch {
            $failed += $service
            Add-Content -Path $auditLog -Value "Audit failed or reported vulnerabilities." -Encoding UTF8
        }
    }
    if ($failed.Count) {
        throw "Python audit failed for $($failed -join ', '); see audits/pip-audit.txt and job logs."
    }
}

function Get-ActionSummaries {
    param([string[]]$Statuses)
    $actionDir = Join-Path $RepoRoot "runtime\actions"
    if (-not (Test-Path $actionDir)) {
        return @()
    }
    $items = @()
    foreach ($file in Get-ChildItem -Path $actionDir -Filter "*.json" -ErrorAction SilentlyContinue) {
        try {
            $record = Get-Content -Raw -Path $file.FullName | ConvertFrom-Json
        }
        catch {
            continue
        }
        if ($Statuses -contains [string]$record.status) {
            $items += [pscustomobject]@{
                action_id = [string]$record.action_id
                request_id = [string]$record.request_id
                action_type = [string]$record.action_type
                status = [string]$record.status
                summary = "$($record.action_type) $($record.target)"
                updated_at = [string]$record.updated_at
            }
        }
    }
    return @($items | Sort-Object updated_at -Descending | Select-Object -First 12)
}

function Get-StaleApprovedActions {
    $actionDir = Join-Path $RepoRoot "runtime\actions"
    if (-not (Test-Path $actionDir)) {
        return @()
    }
    $cutoff = (Get-Date).ToUniversalTime().AddHours(-24)
    $items = @()
    foreach ($file in Get-ChildItem -Path $actionDir -Filter "*.json" -ErrorAction SilentlyContinue) {
        try {
            $record = Get-Content -Raw -Path $file.FullName | ConvertFrom-Json
            $updated = [datetime]$record.updated_at
        }
        catch {
            continue
        }
        if ([string]$record.status -eq "approved" -and $updated.ToUniversalTime() -lt $cutoff) {
            $items += [pscustomobject]@{
                action_id = [string]$record.action_id
                request_id = [string]$record.request_id
                action_type = [string]$record.action_type
                status = [string]$record.status
                summary = "$($record.action_type) $($record.target)"
                updated_at = [string]$record.updated_at
            }
        }
    }
    return @($items | Sort-Object updated_at -Descending | Select-Object -First 12)
}

function Write-SkillDrafts {
    $actionDir = Join-Path $RepoRoot "runtime\actions"
    $draftDir = Join-Path $RepoRoot "runtime\skill-drafts"
    if (-not (Test-Path $actionDir)) {
        return @()
    }
    New-Item -ItemType Directory -Force -Path $draftDir | Out-Null
    $cutoff = (Get-Date).ToUniversalTime().AddDays(-7)
    $groups = @{}
    foreach ($file in Get-ChildItem -Path $actionDir -Filter "*.json" -ErrorAction SilentlyContinue) {
        try {
            $record = Get-Content -Raw -Path $file.FullName | ConvertFrom-Json
            $updated = [datetime]$record.updated_at
        }
        catch {
            continue
        }
        if ([string]$record.status -ne "executed" -or $updated.ToUniversalTime() -lt $cutoff) {
            continue
        }
        $key = "$($record.action_type):$($record.target)"
        if (-not $groups.ContainsKey($key)) {
            $groups[$key] = 0
        }
        $groups[$key] += 1
    }
    $drafts = @()
    foreach ($key in $groups.Keys) {
        if ($groups[$key] -lt 3) {
            continue
        }
        $slug = ($key.ToLower() -replace "[^a-z0-9]+", "-").Trim("-")
        if (-not $slug) {
            $slug = "action-pattern"
        }
        if ($slug.Length -gt 64) {
            $slug = $slug.Substring(0, 64)
        }
        $file = Join-Path $draftDir "$((Get-Date).ToString("yyyy-MM-dd"))-$slug.md"
        $content = @"
# Draft skill proposal for $key

Successful executions in the last 7 days: $($groups[$key])

Proposed next step: review the pattern, add tests, and promote through a PR only if useful.
"@
        Set-Content -Path $file -Value $content -Encoding UTF8
        $drafts += "Draft skill proposal for $key ($file)"
    }
    return @($drafts | Select-Object -First 10)
}

$checks = @()
$checks += New-Check "python tests" { Invoke-Native -File "uv" -CommandArgs @("run", "--extra", "dev", "pytest") -WorkingDirectory (Join-Path $RepoRoot "services\org-control") }
$checks += New-Check "python dependency audit" { Test-PythonDependencyAudit }
$checks += New-Check "control room build" { Invoke-Native -File "npm" -CommandArgs @("run", "build") -WorkingDirectory (Join-Path $RepoRoot "apps\control-room") }
$checks += New-Check "npm audit" { Invoke-Native -File "npm" -CommandArgs @("audit", "--audit-level=high") -WorkingDirectory (Join-Path $RepoRoot "apps\control-room") }
$checks += New-Check "no em dash scan" { Test-NoEmDash }
$checks += New-Check "secret placeholder scan" { Test-NoTrackedSecrets }
$checks += New-Check "docker compose config" { Invoke-Native -File "docker" -CommandArgs @("compose", "config", "--quiet") -WorkingDirectory $RepoRoot }
if (-not $NoDockerSmoke) {
    $checks += New-Check "docker health smoke" { Invoke-Native -File "powershell" -CommandArgs @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ".\scripts\verify.ps1") -WorkingDirectory $RepoRoot }
}
else {
    $checks += [pscustomobject]@{
        name = "docker health smoke"
        status = "skipped"
        summary = "skipped by NoDockerSmoke"
        duration_ms = 0
    }
}

$failedActions = Get-ActionSummaries @("failed", "blocked")
$staleActions = Get-StaleApprovedActions
$skillDrafts = Write-SkillDrafts
$failedChecks = @($checks | Where-Object { $_.status -eq "failed" })
$findings = @()
foreach ($check in $failedChecks) {
    $findings += [pscustomobject]@{
        severity = "medium"
        title = "Maintenance check failed: $($check.name)"
        summary = $check.summary
        recommended_action = "Inspect the failing check locally and patch through a PR."
    }
}
if ($failedActions.Count -gt 0) {
    $findings += [pscustomobject]@{
        severity = "medium"
        title = "Failed or blocked actions need review"
        summary = "$($failedActions.Count) failed or blocked actions were found."
        recommended_action = "Review action details in Control Room or the action ledger."
    }
}
if ($staleActions.Count -gt 0) {
    $findings += [pscustomobject]@{
        severity = "low"
        title = "Approved actions are stale"
        summary = "$($staleActions.Count) approved actions are older than 24 hours."
        recommended_action = "Approve execution, deny, or refresh the action."
    }
}
if ($skillDrafts.Count -gt 0) {
    $findings += [pscustomobject]@{
        severity = "info"
        title = "Draft skill proposals created"
        summary = "$($skillDrafts.Count) repeated success patterns were detected."
        recommended_action = "Review drafts before promoting any skill."
    }
}

$overallStatus = "passed"
if ($failedChecks.Count -gt 0) {
    $overallStatus = "failed"
}
elseif ($findings.Count -gt 0) {
    $overallStatus = "degraded"
}

$recommendations = @()
if ($failedChecks.Count -gt 0) {
    $recommendations += "Fix failed maintenance checks before adding new capabilities."
}
if ($failedActions.Count -gt 0) {
    $recommendations += "Review failed and blocked actions."
}
if ($staleActions.Count -gt 0) {
    $recommendations += "Clear stale approvals."
}
if ($skillDrafts.Count -gt 0) {
    $recommendations += "Review draft skill proposals."
}
if ($recommendations.Count -eq 0) {
    $recommendations += "No immediate local maintenance action is required."
}

$reportId = "maint-$([guid]::NewGuid())"
$createdAt = (Get-Date).ToUniversalTime().ToString("o")
$report = [pscustomobject]@{
    report_id = $reportId
    created_at = $createdAt
    status = $overallStatus
    summary = "Maintenance run completed in $Mode mode with $($failedChecks.Count) failed checks and $($findings.Count) findings."
    checks = $checks
    findings = @($findings | Select-Object -First 20)
    failed_actions = @($failedActions | Select-Object -First 12)
    stale_actions = @($staleActions | Select-Object -First 12)
    skill_proposals = @($skillDrafts | Select-Object -First 10)
    recommended_next_actions = @($recommendations | Select-Object -First 10)
    github_issue_url = ""
    github_pr_url = ""
    source = "run-maintenance-$($Mode.ToLower())"
}

$jsonPath = Join-Path $OutputDir "$reportId.json"
$mdPath = Join-Path $OutputDir "$reportId.md"
$latestJson = Join-Path $OutputDir "latest.json"
$latestMd = Join-Path $OutputDir "latest.md"
$report | ConvertTo-Json -Depth 8 | Set-Content -Path $jsonPath -Encoding UTF8
$report | ConvertTo-Json -Depth 8 | Set-Content -Path $latestJson -Encoding UTF8

$markdown = @"
# Agent Org Maintenance Report

Report: $reportId
Status: $overallStatus
Created: $createdAt

## Checks
$(@($checks | ForEach-Object { "- $($_.status): $($_.name), $($_.summary)" }) -join "`n")

## Findings
$(@($findings | ForEach-Object { "- $($_.severity): $($_.title), $($_.summary)" }) -join "`n")

## Recommended Next Actions
$(@($recommendations | ForEach-Object { "- $_" }) -join "`n")
"@
$markdown | Set-Content -Path $mdPath -Encoding UTF8
$markdown | Set-Content -Path $latestMd -Encoding UTF8

Write-Host "maintenance_report=$jsonPath"
Write-Host "maintenance_status=$overallStatus"
Write-Host "failed_checks=$($failedChecks.Count)"

if (-not $NoPost) {
    $token = Get-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN"
    if ($token) {
        try {
            $headers = @{ "X-Agent-Org-Token" = $token }
            Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/maintenance/reports" -Headers $headers -ContentType "application/json" -Body ($report | ConvertTo-Json -Depth 8) -TimeoutSec 10 | Out-Null
            Write-Host "org_control_post=posted"
        }
        catch {
            Write-Host "org_control_post=skipped"
        }
    }
    else {
        Write-Host "org_control_post=skipped"
    }
}

if ($FailOnFinding -and $overallStatus -ne "passed") {
    exit 1
}
