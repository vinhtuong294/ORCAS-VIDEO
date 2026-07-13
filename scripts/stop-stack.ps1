$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

Push-Location $Root
try {
    docker compose down | Out-Host
    Write-Host "ORCAS local stack stopped."
} finally {
    Pop-Location
}
