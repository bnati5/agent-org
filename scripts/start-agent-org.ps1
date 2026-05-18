$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$LogDir = Join-Path $RepoRoot "runtime\startup"
$LogFile = Join-Path $LogDir "startup.log"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-StartupLog {
    param([string]$Message)
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$timestamp] $Message"
    Add-Content -Path $LogFile -Value $line
    Write-Host $line
}

function Fail {
    param([string]$Message)
    Write-StartupLog "ERROR: $Message"
    throw $Message
}

function Test-DockerReady {
    cmd.exe /c "docker info >NUL 2>NUL"
    return $LASTEXITCODE -eq 0
}

function Wait-HttpOk {
    param(
        [string]$Name,
        [string]$Uri,
        [int]$Seconds = 120
    )
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Uri -TimeoutSec 3
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) {
                Write-StartupLog "$Name reachable"
                return
            }
        }
        catch {
            Start-Sleep -Seconds 2
        }
    }
    Fail "$Name did not become reachable at $Uri"
}

function Start-DockerDesktop {
    if (Test-DockerReady) {
        Write-StartupLog "Docker engine already ready"
        return
    }

    $dockerDesktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path $dockerDesktop)) {
        Fail "Docker Desktop executable not found"
    }

    Write-StartupLog "Starting Docker Desktop"
    Start-Process -FilePath $dockerDesktop -ArgumentList "-Autostart" -WindowStyle Hidden

    $deadline = (Get-Date).AddMinutes(5)
    while ((Get-Date) -lt $deadline) {
        if (Test-DockerReady) {
            Write-StartupLog "Docker engine ready"
            return
        }
        Start-Sleep -Seconds 5
    }
    Fail "Docker engine did not become ready"
}

function Start-ComposeStack {
    Write-StartupLog "Starting Agent Org Docker stack"
    Push-Location $RepoRoot
    try {
        docker compose up -d
        if ($LASTEXITCODE -ne 0) {
            Fail "docker compose up failed"
        }
    }
    finally {
        Pop-Location
    }

    Wait-HttpOk -Name "org-control readiness" -Uri "http://127.0.0.1:8000/ready" -Seconds 180
    Wait-HttpOk -Name "Control Room" -Uri "http://127.0.0.1:3000/" -Seconds 120
}

function Start-HermesGateway {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        Write-StartupLog "WARNING: wsl.exe is not available, skipping Hermes gateway"
        return
    }

    Write-StartupLog "Ensuring WSL2 Hermes gateway is running"
    $script = @'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
mkdir -p "$HOME/.hermes"
mkdir -p "$HOME/.hermes/logs"

if ! command -v hermes >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/hermes" ]; then
  echo "hermes=missing"
  exit 20
fi

cat > "$HOME/.hermes/run-gateway.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
exec "$HOME/.local/bin/hermes" gateway run
EOF
chmod 700 "$HOME/.hermes/run-gateway.sh"

gateway_is_running() {
  status_output="$("$HOME/.local/bin/hermes" gateway status 2>/dev/null || true)"
  printf "%s\n" "$status_output" | grep -q "Gateway is running"
}

if gateway_is_running; then
  echo "hermes_gateway=running"
  exit 0
fi

if command -v tmux >/dev/null 2>&1; then
  if tmux has-session -t hermes-gateway >/dev/null 2>&1; then
    tmux kill-session -t hermes-gateway || true
  fi
  tmux new-session -d -s hermes-gateway "$HOME/.hermes/run-gateway.sh"
  sleep 8
else
  nohup "$HOME/.hermes/run-gateway.sh" >> "$HOME/.hermes/logs/gateway.log" 2>&1 &
  sleep 8
fi

if gateway_is_running; then
  echo "hermes_gateway=started"
  exit 0
fi

echo "hermes_gateway=failed"
exit 21
'@

    $wslScript = ($script -replace "`r", "").TrimEnd() + "`n"
    $output = $wslScript | wsl.exe bash -s
    $exitCode = $LASTEXITCODE
    foreach ($line in $output) {
        if ($line -match "token|secret|password|key|credential|authorization|bearer|ntfy|topic|webhook") {
            continue
        }
        Write-StartupLog "WSL: $line"
    }
    if ($exitCode -ne 0) {
        Write-StartupLog "WARNING: Hermes gateway did not start, Docker stack remains available"
        return
    }
}

Write-StartupLog "Agent Org startup begin"
Start-DockerDesktop
Start-ComposeStack
Start-HermesGateway
Write-StartupLog "Agent Org startup complete"
