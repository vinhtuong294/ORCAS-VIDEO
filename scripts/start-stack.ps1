$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Push-Location $Root
try {
    docker compose up -d | Out-Host
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/healthz" -TimeoutSec 15
    Write-Host "Backend health: $($health.status)"
    Write-Host "Backend URL: http://127.0.0.1:8000"
} finally {
    Pop-Location
}
