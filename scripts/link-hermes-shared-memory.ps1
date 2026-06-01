$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$SharedMemoryDir = Join-Path $RepoRoot "runtime\memory"

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $resolved = Resolve-Path $WindowsPath
    $drive = $resolved.Path.Substring(0, 1).ToLowerInvariant()
    $rest = $resolved.Path.Substring(2).Replace("\", "/")
    return "/mnt/$drive$rest"
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "wsl.exe is not available. WSL2 Hermes shared memory cannot be linked."
}

New-Item -ItemType Directory -Force -Path $SharedMemoryDir | Out-Null
$WslSharedMemoryDir = Convert-ToWslPath $SharedMemoryDir

$LinkCommand = @'
set -euo pipefail
shared="$1"
hermes_home="$HOME/.hermes"
hermes_memory="$hermes_home/memories"
mkdir -p "$shared" "$hermes_home"

if [ -L "$hermes_memory" ]; then
  current="$(readlink -f "$hermes_memory")"
  expected="$(readlink -f "$shared")"
  if [ "$current" = "$expected" ]; then
    echo "Hermes shared memory link already configured"
    exit 0
  fi
  echo "Hermes memories symlink points somewhere else: $current" >&2
  exit 1
fi

if [ -d "$hermes_memory" ]; then
  for name in MEMORY.md USER.md; do
    if [ -f "$hermes_memory/$name" ] && [ -f "$shared/$name" ] && ! cmp -s "$hermes_memory/$name" "$shared/$name"; then
      echo "Memory conflict for $name. Merge the files manually before linking." >&2
      exit 1
    fi
    if [ -f "$hermes_memory/$name" ] && [ ! -f "$shared/$name" ]; then
      cp "$hermes_memory/$name" "$shared/$name"
    fi
  done
  stamp="$(date +%Y%m%d%H%M%S)"
  backup="$hermes_home/memories.phase0n.bak.$stamp"
  mv "$hermes_memory" "$backup"
  echo "Existing Hermes memories directory backed up to $backup"
fi

ln -s "$shared" "$hermes_memory"
echo "Hermes shared memory linked to $shared"
'@

$TempScript = New-TemporaryFile
try {
    Set-Content -Path $TempScript -Value ($LinkCommand -replace "`r`n", "`n") -Encoding ASCII -NoNewline
    $WslScript = Convert-ToWslPath $TempScript
    wsl.exe bash $WslScript $WslSharedMemoryDir
}
finally {
    Remove-Item -LiteralPath $TempScript -Force -ErrorAction SilentlyContinue
}
