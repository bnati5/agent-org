$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

function Fail {
    param([string]$Message)
    throw $Message
}

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $resolved = Resolve-Path $WindowsPath
    $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
    $rest = $resolved.Path.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

function Write-LfFile {
    param(
        [string]$Path,
        [string]$Content
    )
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $normalized = $Content.Replace("`r`n", "`n").Replace("`r", "`n")
    if (-not $normalized.EndsWith("`n")) {
        $normalized = "$normalized`n"
    }
    [System.IO.File]::WriteAllText($Path, $normalized, $utf8NoBom)
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Fail "wsl.exe is not available"
}

$hardenScript = @'
from __future__ import annotations

from pathlib import Path

config_path = Path.home() / ".hermes" / "config.yaml"
if not config_path.exists():
    raise SystemExit("Hermes config not found at ~/.hermes/config.yaml")

text = config_path.read_text(encoding="utf-8")
lines = text.splitlines()

def replace_top_level_block(input_lines: list[str], key: str, replacement: list[str]) -> list[str]:
    start = None
    for index, line in enumerate(input_lines):
        if line == f"{key}:":
            start = index
            break
    if start is None:
        return input_lines + replacement
    end = start + 1
    while end < len(input_lines):
        line = input_lines[end]
        if line and not line.startswith((" ", "\t")):
            break
        end += 1
    return input_lines[:start] + replacement + input_lines[end:]

restricted_block = [
    "platform_toolsets:",
    "  telegram:",
    "  - agent-org-control",
    "  cli:",
    "  - agent-org-control",
]
known_block = [
    "known_plugin_toolsets:",
    "  telegram:",
    "  - agent-org-control",
    "  cli:",
    "  - agent-org-control",
]

updated = replace_top_level_block(lines, "platform_toolsets", restricted_block)
updated = replace_top_level_block(updated, "known_plugin_toolsets", known_block)

backup_path = config_path.with_suffix(config_path.suffix + ".phase0d.bak")
backup_path.write_text(text, encoding="utf-8")
config_path.write_text("\n".join(updated) + "\n", encoding="utf-8")
print("Hermes platform toolsets restricted to agent-org-control")
print("Backup created: present")
'@

$tempScript = New-TemporaryFile
try {
    Write-LfFile -Path $tempScript -Content $hardenScript
    $wslScript = Convert-ToWslPath $tempScript
    wsl.exe bash -lc "python3 '$wslScript'"
    if ($LASTEXITCODE -ne 0) {
        Fail "Failed to harden Hermes config"
    }
}
finally {
    Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
}
