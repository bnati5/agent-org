[CmdletBinding()]
param(
    [switch]$RequireAnyHermes,
    [switch]$RequireGatewayActive
)

$ErrorActionPreference = "Stop"

function Invoke-WslCommand {
    param([string]$Script)
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
        return [pscustomobject]@{
            ExitCode = 127
            Output = @("wsl_available=false")
        }
    }
    $tempScript = New-TemporaryFile
    try {
        $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
        [System.IO.File]::WriteAllText($tempScript, $Script.Replace("`r`n", "`n").Replace("`r", "`n"), $utf8NoBom)
        $resolved = Resolve-Path $tempScript
        $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
        $rest = $resolved.Path.Substring(2).Replace("\", "/")
        $wslPath = "/mnt/$drive$rest"
        $output = & wsl.exe --exec bash $wslPath 2>&1
        return [pscustomobject]@{
            ExitCode = $LASTEXITCODE
            Output = @($output)
        }
    }
    finally {
        Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
    }
}

function Get-WindowsHermesCommand {
    $pathCommand = Get-Command hermes -ErrorAction SilentlyContinue
    if ($pathCommand) {
        return $pathCommand.Source
    }

    $localHermesCmd = Join-Path $env:LOCALAPPDATA "hermes\bin\hermes.cmd"
    if (Test-Path $localHermesCmd) {
        return $localHermesCmd
    }

    $localHermes = Join-Path $env:LOCALAPPDATA "hermes\bin\hermes.exe"
    if (Test-Path $localHermes) {
        return $localHermes
    }

    $localHermesPs = Join-Path $env:LOCALAPPDATA "hermes\bin\hermes.ps1"
    if (Test-Path $localHermesPs) {
        return $localHermesPs
    }

    return $null
}

function Test-GatewayRunningText {
    param([string[]]$Output)
    return [bool](@($Output | Where-Object { $_ -match "Gateway is running" }).Count)
}

function Write-SafeLine {
    param([string]$Line)
    Write-Host ($Line -replace ([string][char]0x2014), "-")
}

$wslResult = Invoke-WslCommand @'
set -euo pipefail
echo "wsl_available=true"
hermes_cmd=""
if command -v hermes >/dev/null 2>&1; then
  hermes_cmd="$(command -v hermes)"
elif [ -x "$HOME/.local/bin/hermes" ]; then
  hermes_cmd="$HOME/.local/bin/hermes"
fi
if [ -n "$hermes_cmd" ]; then
  echo "wsl_hermes_present=true"
  "$hermes_cmd" --version 2>/dev/null | sed 's/^/wsl_hermes_version=/'
  "$hermes_cmd" gateway status 2>&1 | sed 's/^/wsl_gateway_status=/'
else
  echo "wsl_hermes_present=false"
fi
'@

foreach ($line in $wslResult.Output) {
    Write-SafeLine $line
}

$windowsHermes = Get-WindowsHermesCommand
if ($windowsHermes) {
    Write-Host "windows_hermes_present=true"
    $versionOutput = & $windowsHermes --version 2>&1
    foreach ($line in @($versionOutput)) {
        Write-SafeLine "windows_hermes_version=$line"
    }
    $statusOutput = & $windowsHermes gateway status 2>&1
    foreach ($line in @($statusOutput)) {
        Write-SafeLine "windows_gateway_status=$line"
    }
}
else {
    Write-Host "windows_hermes_present=false"
    $statusOutput = @()
}

$wslPresent = [bool](@($wslResult.Output | Where-Object { $_ -eq "wsl_hermes_present=true" }).Count)
$windowsPresent = [bool]$windowsHermes
$wslGatewayRunning = Test-GatewayRunningText -Output $wslResult.Output
$windowsGatewayRunning = Test-GatewayRunningText -Output @($statusOutput)

if ($wslPresent) {
    Write-Host "recommendation=use_wsl_currently_configured"
}
elseif ($windowsPresent) {
    Write-Host "recommendation=use_native_windows_beta"
}
else {
    Write-Host "recommendation=install_hermes_wsl_or_native_windows"
}

if ($RequireAnyHermes -and -not ($wslPresent -or $windowsPresent)) {
    throw "Hermes is not installed in WSL2 or native Windows."
}

if ($RequireGatewayActive -and -not ($wslGatewayRunning -or $windowsGatewayRunning)) {
    throw "Hermes gateway is not active in WSL2 or native Windows."
}
