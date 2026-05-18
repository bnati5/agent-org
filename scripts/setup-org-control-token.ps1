[CmdletBinding()]
param(
    [switch]$Rotate,
    [switch]$RotateHuman,
    [switch]$MirrorToHermes,
    [string]$OrgControlUrl = "http://127.0.0.1:8000"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

$EnvPath = Join-Path $RepoRoot ".env"
$ExamplePath = Join-Path $RepoRoot ".env.example"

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

function Get-DotEnvValue {
    param([string]$Name)
    if (-not (Test-Path $EnvPath)) {
        return ""
    }
    $escaped = [regex]::Escape($Name)
    $line = Get-Content $EnvPath | Where-Object { $_ -match "^$escaped=" } | Select-Object -First 1
    if (-not $line) {
        return ""
    }
    return ($line -replace "^$escaped=", "").Trim()
}

function Set-DotEnvValue {
    param(
        [string]$Name,
        [string]$Value
    )
    $escaped = [regex]::Escape($Name)
    $line = "$Name=$Value"
    $content = @()
    if (Test-Path $EnvPath) {
        $content = @(Get-Content $EnvPath)
    }
    $updated = $false
    for ($i = 0; $i -lt $content.Count; $i++) {
        if ($content[$i] -match "^$escaped=") {
            $content[$i] = $line
            $updated = $true
        }
    }
    if (-not $updated) {
        $content += $line
    }
    Set-Content -Path $EnvPath -Value $content -Encoding ASCII
}

function New-SecretToken {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RNGCryptoServiceProvider]::new()
    try {
        $rng.GetBytes($bytes)
    }
    finally {
        $rng.Dispose()
    }
    return [Convert]::ToBase64String($bytes)
}

function Mirror-TokenToHermes {
    param(
        [string]$Token,
        [string]$HumanToken,
        [string]$Url
    )
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        Fail "wsl.exe is not available, cannot mirror token into WSL2"
    }
    $mirrorScript = @'
set -euo pipefail
IFS= read -r org_control_url
IFS= read -r org_control_token
IFS= read -r human_approval_token
env_file="$HOME/.hermes/.env"
mkdir -p "$HOME/.hermes"
touch "$env_file"
chmod 600 "$env_file"
update_env() {
  key="$1"
  value="$2"
  tmp="$(mktemp)"
  if grep -q "^${key}=" "$env_file"; then
    awk -v key="$key" -v value="$value" 'BEGIN { prefix = key "=" } index($0, prefix) == 1 { print key "=" value; next } { print }' "$env_file" > "$tmp"
  else
    cat "$env_file" > "$tmp"
    printf "%s=%s\n" "$key" "$value" >> "$tmp"
  fi
  mv "$tmp" "$env_file"
  chmod 600 "$env_file"
}
update_env "AGENT_ORG_CONTROL_URL" "$org_control_url"
update_env "AGENT_ORG_CONTROL_TOKEN" "$org_control_token"
update_env "AGENT_ORG_CONTROL_HUMAN_TOKEN" "$human_approval_token"
if ! grep -q "^AGENT_ORG_CONTROL_DEPARTMENT=" "$env_file"; then
  printf "%s=%s\n" "AGENT_ORG_CONTROL_DEPARTMENT" "phase0" >> "$env_file"
fi
if ! grep -q "^AGENT_ORG_CONTROL_SOURCE=" "$env_file"; then
  printf "%s=%s\n" "AGENT_ORG_CONTROL_SOURCE" "hermes_telegram" >> "$env_file"
fi
echo "WSL2 Hermes org-control settings updated: present"
'@
    $payload = "$Url`n$Token`n$HumanToken"
    $tempScript = New-TemporaryFile
    try {
        Write-LfFile -Path $tempScript -Content $mirrorScript
        $wslScript = Convert-ToWslPath $tempScript
        $payload | wsl.exe bash $wslScript
        if ($LASTEXITCODE -ne 0) {
            Fail "Failed to mirror token into WSL2 ~/.hermes/.env"
        }
    }
    finally {
        Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Test-Path $EnvPath)) {
    if (-not (Test-Path $ExamplePath)) {
        Fail ".env.example was not found at $ExamplePath"
    }
    Copy-Item -Path $ExamplePath -Destination $EnvPath
    Write-Host "Created local .env from .env.example"
}

$currentToken = Get-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN"
if ($Rotate -or [string]::IsNullOrWhiteSpace($currentToken)) {
    $newToken = New-SecretToken
    Set-DotEnvValue "ORG_CONTROL_GATEWAY_TOKEN" $newToken
    $currentToken = $newToken
    if ($Rotate) {
        Write-Host "ORG_CONTROL_GATEWAY_TOKEN rotated: present"
    }
    else {
        Write-Host "ORG_CONTROL_GATEWAY_TOKEN generated: present"
    }
}
else {
    Write-Host "ORG_CONTROL_GATEWAY_TOKEN already configured: present"
}

$currentHumanToken = Get-DotEnvValue "HUMAN_APPROVAL_TOKEN"
if ($RotateHuman -or [string]::IsNullOrWhiteSpace($currentHumanToken)) {
    $newHumanToken = New-SecretToken
    Set-DotEnvValue "HUMAN_APPROVAL_TOKEN" $newHumanToken
    $currentHumanToken = $newHumanToken
    if ($RotateHuman) {
        Write-Host "HUMAN_APPROVAL_TOKEN rotated: present"
    }
    else {
        Write-Host "HUMAN_APPROVAL_TOKEN generated: present"
    }
}
else {
    Write-Host "HUMAN_APPROVAL_TOKEN already configured: present"
}

if ($MirrorToHermes) {
    Mirror-TokenToHermes -Token $currentToken -HumanToken $currentHumanToken -Url $OrgControlUrl
}

Write-Host "Token value was not printed."
if ($MirrorToHermes) {
    Write-Host "WSL2 ~/.hermes/.env has AGENT_ORG_CONTROL_TOKEN: present"
    Write-Host "WSL2 ~/.hermes/.env has AGENT_ORG_CONTROL_HUMAN_TOKEN: present"
}
else {
    Write-Host "Mirror the same local .env value into WSL2 ~/.hermes/.env as AGENT_ORG_CONTROL_TOKEN."
    Write-Host "Mirror the same local .env value into WSL2 ~/.hermes/.env as AGENT_ORG_CONTROL_HUMAN_TOKEN."
}
Write-Host "Then restart the Docker stack and Hermes gateway."
