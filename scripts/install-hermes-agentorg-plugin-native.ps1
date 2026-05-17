$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$PluginSource = Join-Path $RepoRoot "integrations\hermes\plugins\agent-org-control"
$HermesHome = Join-Path $env:LOCALAPPDATA "hermes"
$PluginDestination = Join-Path $HermesHome "plugins\agent-org-control"

if (-not (Test-Path $PluginSource)) {
    throw "Hermes plugin source not found at $PluginSource"
}

New-Item -ItemType Directory -Force -Path $PluginDestination | Out-Null
Copy-Item -Path (Join-Path $PluginSource "*") -Destination $PluginDestination -Recurse -Force

$HermesCommand = Get-Command hermes -ErrorAction SilentlyContinue
if (-not $HermesCommand) {
    $candidate = Join-Path $HermesHome "bin\hermes.cmd"
    if (Test-Path $candidate) {
        $HermesCommand = [pscustomobject]@{ Source = $candidate }
    }
}

if (-not $HermesCommand) {
    $candidate = Join-Path $HermesHome "bin\hermes.exe"
    if (Test-Path $candidate) {
        $HermesCommand = [pscustomobject]@{ Source = $candidate }
    }
}

if (-not $HermesCommand) {
    $candidate = Join-Path $HermesHome "bin\hermes.ps1"
    if (Test-Path $candidate) {
        $HermesCommand = [pscustomobject]@{ Source = $candidate }
    }
}

if ($HermesCommand) {
    & $HermesCommand.Source plugins enable agent-org-control | Out-Null
    Write-Host "Native Windows Hermes plugin installed and enabled"
}
else {
    Write-Host "Native Windows Hermes plugin copied, but hermes is not on PATH"
    Write-Host "Install Hermes native Windows, open a new terminal, then run this script again"
}

Write-Host "Plugin path: $PluginDestination"
Write-Host "Set AGENT_ORG_CONTROL_URL and AGENT_ORG_CONTROL_TOKEN in %LOCALAPPDATA%\hermes\.env before live use."
