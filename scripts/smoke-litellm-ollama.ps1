$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $RepoRoot

if (-not (Test-Path ".env")) {
    Write-Host "Skipping live LiteLLM/Ollama smoke test because .env is missing"
    exit 0
}

$envLines = Get-Content ".env"
$key = ($envLines | Where-Object { $_ -like "LITELLM_MASTER_KEY=*" }) -replace "^LITELLM_MASTER_KEY=", ""
$model = ($envLines | Where-Object { $_ -like "OLLAMA_DEFAULT_MODEL=*" }) -replace "^OLLAMA_DEFAULT_MODEL=", ""
if (-not $model) {
    $model = "qwen3:8b"
}

$ollamaModels = ollama list 2>$null
$ollamaText = $ollamaModels -join "`n"
if ($LASTEXITCODE -ne 0 -or -not ($ollamaText -match [regex]::Escape($model))) {
    Write-Host "Skipping live LiteLLM/Ollama smoke test because Ollama model '$model' is not available"
    exit 0
}

docker compose up -d litellm

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:4000/health/readiness" -TimeoutSec 2
        if ($health.status -eq "healthy") {
            $ready = $true
            break
        }
    }
    catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $ready) {
    throw "LiteLLM did not become ready"
}

$headers = @{ Authorization = "Bearer $key" }
$body = @{
    model = "agentorg-default"
    messages = @(
        @{
            role = "user"
            content = "Reply with OK."
        }
    )
    max_tokens = 16
} | ConvertTo-Json -Depth 6

$response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:4000/v1/chat/completions" -Headers $headers -ContentType "application/json" -Body $body -TimeoutSec 120
if (-not $response.choices) {
    throw "LiteLLM did not return chat choices"
}

Write-Host "Live LiteLLM/Ollama smoke test passed"
