$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $resolved = Resolve-Path $WindowsPath
    $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
    $rest = $resolved.Path.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

function Quote-Bash {
    param([string]$Value)
    return "'" + $Value.Replace("'", "'\''") + "'"
}

function Invoke-Wsl {
    param([string]$Command)
    wsl.exe bash -lc $Command
}

function Invoke-WslPython {
    param(
        [string]$Code,
        [hashtable]$Environment = @{}
    )
    $tempFile = New-TemporaryFile
    try {
        Set-Content -Path $tempFile -Value $Code -Encoding UTF8
        $wslPath = Convert-ToWslPath $tempFile
        $envPrefix = ""
        foreach ($key in $Environment.Keys) {
            $envPrefix += "$key=$(Quote-Bash ([string]$Environment[$key])) "
        }
        Invoke-Wsl "$envPrefix python3 $(Quote-Bash $wslPath)"
    }
    finally {
        Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Host "Skipping Hermes smoke because wsl.exe is not available"
    exit 0
}

$ReachabilityPython = @'
import json
import urllib.request

urls = ["http://127.0.0.1:8000"]
try:
    with open("/etc/resolv.conf", "r", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("nameserver "):
                host = line.split()[1].strip()
                if host:
                    urls.append(f"http://{host}:8000")
                break
except OSError:
    pass

for url in urls:
    try:
        with urllib.request.urlopen(f"{url}/health", timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        if data.get("status") == "ok":
            print(url)
            raise SystemExit(0)
    except Exception:
        continue

raise SystemExit("org-control is not reachable from WSL2")
'@

$OrgControlUrl = Invoke-WslPython -Code $ReachabilityPython
if (-not $OrgControlUrl) {
    throw "org-control is not reachable from WSL2"
}
$OrgControlUrl = ($OrgControlUrl | Select-Object -First 1).Trim()
Write-Host "WSL2 can reach org-control at $OrgControlUrl"

$PluginCheck = Invoke-Wsl 'test -f "$HOME/.hermes/plugins/agent-org-control/__init__.py" && echo present || echo missing'
if ($PluginCheck.Trim() -ne "present") {
    Write-Host "Skipping Hermes plugin smoke because agent-org-control is not installed in WSL2"
    exit 0
}

$HermesCheck = Invoke-Wsl 'if command -v hermes >/dev/null 2>&1 || test -x "$HOME/.local/bin/hermes"; then echo present; else echo missing; fi'
if ($HermesCheck.Trim() -ne "present") {
    Write-Host "Hermes is not installed in WSL2. Plugin import smoke will still run."
}

$PluginSmokePython = @'
import importlib.util
import json
import os
from pathlib import Path

env_path = Path.home() / ".hermes" / ".env"
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

plugin_path = Path.home() / ".hermes" / "plugins" / "agent-org-control" / "__init__.py"
spec = importlib.util.spec_from_file_location("agent_org_control_plugin", plugin_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
result = json.loads(module._handle_agentorg_request({"message": "Phase 0C WSL smoke test.", "source": "hermes_smoke"}))
if not result.get("success"):
    raise SystemExit(result.get("error", "plugin smoke failed"))
request_id = result.get("response", {}).get("request_id")
if not request_id:
    raise SystemExit("plugin smoke did not return request_id")
print(f"Hermes plugin smoke passed with request_id {request_id}")
'@

Invoke-WslPython -Code $PluginSmokePython -Environment @{ AGENT_ORG_CONTROL_URL = $OrgControlUrl }
