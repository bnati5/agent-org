$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$PluginSource = Join-Path $RepoRoot "integrations\hermes\plugins\agent-org-control"

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $resolved = Resolve-Path $WindowsPath
    $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
    $rest = $resolved.Path.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "wsl.exe is not available. Install or enable WSL2 before installing the Hermes plugin."
}

if (-not (Test-Path $PluginSource)) {
    throw "Hermes plugin source not found at $PluginSource"
}

$WslPluginSource = Convert-ToWslPath $PluginSource

$InstallCommand = @'
set -euo pipefail
src="$1"
dest="$HOME/.hermes/plugins/agent-org-control"
mkdir -p "$dest"
cp -R "$src/." "$dest/"
hermes_cmd=""
if command -v hermes >/dev/null 2>&1; then
  hermes_cmd="$(command -v hermes)"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  hermes_cmd="$HOME/.local/bin/hermes"
fi
if [ -n "$hermes_cmd" ]; then
  "$hermes_cmd" plugins enable agent-org-control >/dev/null
  echo "Hermes plugin installed and enabled"
else
  echo "Hermes is not installed in WSL2. Install Hermes, then rerun this script to enable the plugin."
fi
echo "If Telegram cannot approve actions, run scripts/setup-org-control-token.ps1 -MirrorToHermes and restart Hermes."
echo "For shared persistent memory, run scripts/link-hermes-shared-memory.ps1 once from PowerShell."
'@

$TempScript = New-TemporaryFile
try {
    Set-Content -Path $TempScript -Value ($InstallCommand -replace "`r`n", "`n") -Encoding ASCII -NoNewline
    $WslScript = Convert-ToWslPath $TempScript
    wsl.exe bash $WslScript $WslPluginSource
}
finally {
    Remove-Item -LiteralPath $TempScript -Force -ErrorAction SilentlyContinue
}
