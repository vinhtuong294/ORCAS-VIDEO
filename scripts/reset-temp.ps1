param(
    [string]$SourceDatabase = "orcas_prod",
    [string]$TempDatabase = "orcas_temp",
    [string]$User = "orcas_user",
    [string]$Container = "orcas-postgres"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$ContainerDump = "/tmp/reset_${SourceDatabase}_to_${TempDatabase}_${Timestamp}.dump"

Push-Location $Root
try {
    docker compose up -d postgres | Out-Host
    docker exec $Container pg_dump -U $User -d $SourceDatabase -Fc -f $ContainerDump | Out-Host
    docker exec $Container dropdb -U $User --if-exists $TempDatabase | Out-Host
    docker exec $Container createdb -U $User $TempDatabase | Out-Host
    docker exec $Container pg_restore -U $User -d $TempDatabase --clean --if-exists --no-owner $ContainerDump | Out-Host
    docker exec $Container rm -f $ContainerDump | Out-Host
    Write-Host "Reset complete: $TempDatabase now matches $SourceDatabase"
} finally {
    Pop-Location
}
