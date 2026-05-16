[CmdletBinding()]
param(
    [switch]$RunVerification
)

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
    Fail "wsl.exe is not available, cannot update WSL2 ~/.hermes/.env"
}

Write-Host "This helper writes Telegram credentials into WSL2 ~/.hermes/.env."
Write-Host "Prompts run inside WSL2. Values are not printed, passed as arguments, or stored in PowerShell variables."

$updateScript = @'
set -euo pipefail
umask 077
env_file="$HOME/.hermes/.env"
mkdir -p "$HOME/.hermes"
touch "$env_file"
chmod 600 "$env_file"

printf "Enter TELEGRAM_BOT_TOKEN from BotFather: "
IFS= read -r -s telegram_bot_token
printf "\n"
if [ -z "$telegram_bot_token" ]; then
  echo "TELEGRAM_BOT_TOKEN cannot be empty" >&2
  exit 1
fi
if [[ ! "$telegram_bot_token" =~ ^[0-9]+:[A-Za-z0-9_-]{20,}$ ]]; then
  echo "TELEGRAM_BOT_TOKEN does not match the expected BotFather token shape" >&2
  exit 1
fi

printf "Enter numeric TELEGRAM_ALLOWED_USERS, comma-separated if more than one: "
IFS= read -r -s telegram_allowed_users
printf "\n"
if [ -z "$telegram_allowed_users" ]; then
  echo "TELEGRAM_ALLOWED_USERS cannot be empty" >&2
  exit 1
fi
if [[ ! "$telegram_allowed_users" =~ ^[0-9]+(,[0-9]+)*$ ]]; then
  echo "TELEGRAM_ALLOWED_USERS must contain only numeric user IDs separated by commas" >&2
  exit 1
fi

update_env() {
  key="$1"
  value="$2"
  tmp="$(mktemp "$HOME/.hermes/.env.tmp.XXXXXX")"
  trap 'rm -f "$tmp"' EXIT
  chmod 600 "$tmp"
  if grep -q "^${key}=" "$env_file"; then
    awk -v key="$key" -v value="$value" 'BEGIN { prefix = key "=" } index($0, prefix) == 1 { print key "=" value; next } { print }' "$env_file" > "$tmp"
  else
    cat "$env_file" > "$tmp"
    printf "%s=%s\n" "$key" "$value" >> "$tmp"
  fi
  mv "$tmp" "$env_file"
  trap - EXIT
  chmod 600 "$env_file"
}
update_env "TELEGRAM_BOT_TOKEN" "$telegram_bot_token"
update_env "TELEGRAM_ALLOWED_USERS" "$telegram_allowed_users"
unset telegram_bot_token
unset telegram_allowed_users
echo "WSL2 Hermes Telegram settings updated: present"
'@

$tempScript = New-TemporaryFile
try {
    Write-LfFile -Path $tempScript -Content $updateScript
    $wslScript = Convert-ToWslPath $tempScript
    wsl.exe bash $wslScript
    if ($LASTEXITCODE -ne 0) {
        Fail "Failed to update WSL2 ~/.hermes/.env"
    }
}
finally {
    Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
}

Write-Host "TELEGRAM_BOT_TOKEN: present"
Write-Host "TELEGRAM_ALLOWED_USERS: present"
Write-Host "Token values were not printed."

if ($RunVerification) {
    powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "verify-live-ops.ps1") -RequireTelegramEnv
}
else {
    Write-Host "Next: run .\scripts\verify-live-ops.ps1 -RequireTelegramEnv"
}
