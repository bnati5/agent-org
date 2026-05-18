param(
    [switch]$RunNow
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "wsl.exe is not available. Install WSL2 before installing the Hermes heartbeat."
}

function Convert-ToWslPath {
    param([string]$Path)
    $fullPath = (Resolve-Path $Path).Path
    if ($fullPath -match "^([A-Za-z]):\\(.*)$") {
        $drive = $matches[1].ToLowerInvariant()
        $rest = $matches[2] -replace "\\", "/"
        return "/mnt/$drive/$rest"
    }
    return $fullPath -replace "\\", "/"
}

$runNowValue = if ($RunNow) { "1" } else { "0" }

$scriptTemplate = @'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
RUN_NOW="__RUN_NOW__"

if command -v hermes >/dev/null 2>&1; then
  HERMES_CMD="$(command -v hermes)"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  HERMES_CMD="$HOME/.local/bin/hermes"
else
  echo "hermes=missing"
  exit 20
fi

ENV_FILE="$HOME/.hermes/.env"
if [ ! -f "$ENV_FILE" ]; then
  echo "hermes_env=missing"
  exit 21
fi

if ! grep -q '^TELEGRAM_HOME_CHANNEL=' "$ENV_FILE"; then
  allowed="$(grep '^TELEGRAM_ALLOWED_USERS=' "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '"' | tr -d "'" | cut -d, -f1 | xargs || true)"
  if [ -z "$allowed" ]; then
    echo "telegram_home_channel=missing"
    exit 22
  fi
  printf '\nTELEGRAM_HOME_CHANNEL=%s\n' "$allowed" >> "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "telegram_home_channel=derived"
else
  echo "telegram_home_channel=present"
fi

mkdir -p "$HOME/.hermes/scripts"
cat > "$HOME/.hermes/scripts/agent-org-heartbeat.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="$HOME/.hermes/.env"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

URL="${AGENT_ORG_CONTROL_URL:-http://127.0.0.1:8000}"
TOKEN="${AGENT_ORG_CONTROL_TOKEN:-}"
STAMP="$(date -Iseconds)"

health_text="$(curl -fsS --max-time 5 "$URL/health" 2>/dev/null || true)"
ready_text="$(curl -fsS --max-time 5 "$URL/ready" 2>/dev/null || true)"
model_text=""
if [ -n "$TOKEN" ]; then
  model_text="$(curl -fsS --max-time 8 -H "X-Agent-Org-Token: $TOKEN" "$URL/v1/models" 2>/dev/null || true)"
fi

health_status="unhealthy"
ready_status="not ready"
model_status="not checked"

if printf "%s" "$health_text" | grep -q '"status"[[:space:]]*:[[:space:]]*"ok"'; then
  health_status="ok"
fi
if printf "%s" "$ready_text" | grep -q '"status"[[:space:]]*:[[:space:]]*"ready"'; then
  ready_status="ready"
fi
if [ -n "$model_text" ]; then
  model_count="$(printf "%s" "$model_text" | grep -o '"id"' | wc -l | tr -d ' ')"
  model_status="$model_count model aliases"
elif [ -z "$TOKEN" ]; then
  model_status="missing gateway token"
else
  model_status="model check failed"
fi

cat <<REPORT
Agent Org heartbeat
time: $STAMP
health: $health_status
ready: $ready_status
models: $model_status
control: $URL
REPORT
EOF
chmod 700 "$HOME/.hermes/scripts/agent-org-heartbeat.sh"
echo "heartbeat_script=installed"

"$HERMES_CMD" cron remove agent-org-heartbeat >/dev/null 2>&1 || true
"$HERMES_CMD" cron create "every 6h" --no-agent --script agent-org-heartbeat.sh --deliver telegram --name agent-org-heartbeat >/dev/null
echo "heartbeat_cron=installed"

if [ "$RUN_NOW" = "1" ]; then
  "$HERMES_CMD" cron run agent-org-heartbeat >/dev/null || true
  echo "heartbeat_run=requested"
fi

if "$HERMES_CMD" cron list 2>/dev/null | grep -qi 'agent-org-heartbeat'; then
  echo "heartbeat_cron=present"
else
  echo "heartbeat_cron=not_listed"
  exit 23
fi
'@

$script = $scriptTemplate.Replace("__RUN_NOW__", $runNowValue)

$wslScript = ($script -replace "`r", "").TrimEnd() + "`n"
$tempDir = Join-Path $RepoRoot "runtime\wsl"
New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
$tempScript = Join-Path $tempDir "install-hermes-heartbeat-cron.sh"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($tempScript, $wslScript, $utf8NoBom)
$wslTempScript = Convert-ToWslPath $tempScript
$output = wsl.exe bash $wslTempScript
$exitCode = $LASTEXITCODE
Remove-Item -Path $tempScript -Force -ErrorAction SilentlyContinue
foreach ($line in $output) {
    if ($line -match "token|secret|password") {
        continue
    }
    Write-Host $line
}
if ($exitCode -ne 0) {
    throw "Hermes heartbeat cron install failed"
}

Write-Host "Hermes heartbeat cron installation passed"
