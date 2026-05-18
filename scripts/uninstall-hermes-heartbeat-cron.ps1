$ErrorActionPreference = "Stop"

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "wsl.exe is not available. Cannot remove the WSL2 Hermes heartbeat."
}

$script = @'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
if command -v hermes >/dev/null 2>&1; then
  HERMES_CMD="$(command -v hermes)"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  HERMES_CMD="$HOME/.local/bin/hermes"
else
  echo "hermes=missing"
  exit 0
fi
"$HERMES_CMD" cron remove agent-org-heartbeat >/dev/null 2>&1 || true
rm -f "$HOME/.hermes/scripts/agent-org-heartbeat.sh"
echo "hermes_heartbeat=removed"
'@

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$tempDir = Join-Path $RepoRoot "runtime\wsl"
New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
$tempScript = Join-Path $tempDir "uninstall-hermes-heartbeat-cron.sh"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($tempScript, (($script -replace "`r", "").TrimEnd() + "`n"), $utf8NoBom)

if ((Resolve-Path $tempScript).Path -match "^([A-Za-z]):\\(.*)$") {
    $drive = $matches[1].ToLowerInvariant()
    $rest = $matches[2] -replace "\\", "/"
    $wslTempScript = "/mnt/$drive/$rest"
}
else {
    $wslTempScript = (Resolve-Path $tempScript).Path -replace "\\", "/"
}

$output = wsl.exe bash $wslTempScript
$exitCode = $LASTEXITCODE
Remove-Item -Path $tempScript -Force -ErrorAction SilentlyContinue
foreach ($line in $output) {
    if ($line -match "token|secret|password|key|credential|authorization|bearer|ntfy|topic|webhook") {
        continue
    }
    Write-Host $line
}
if ($exitCode -ne 0) {
    throw "Hermes heartbeat cron removal failed"
}
