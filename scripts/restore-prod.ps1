param(
    [Parameter(Mandatory = $true)]
    [string]$DumpPath,
    [string]$Database = "orcas_prod",
    [string]$User = "orcas_user",
    [string]$Container = "orcas-postgres",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (-not $Force) {
    Write-Host "This will overwrite database '$Database'."
    Write-Host "Run again with -Force when you are sure:"
    Write-Host "  .\scripts\restore-prod.ps1 -DumpPath `"$DumpPath`" -Force"
    exit 1
}

$Root = Split-Path -Parent $PSScriptRoot
$ResolvedDump = (Resolve-Path $DumpPath).Path
$DumpName = Split-Path $ResolvedDump -Leaf
$ContainerPath = "/tmp/$DumpName"

Push-Location $Root
try {
    docker compose up -d postgres | Out-Host
    docker cp $ResolvedDump "${Container}:$ContainerPath" | Out-Host
    docker exec $Container pg_restore -U $User -d $Database --clean --if-exists --no-owner $ContainerPath | Out-Host
    docker exec $Container rm -f $ContainerPath | Out-Host
    Write-Host "Restore complete: $Database restored from $ResolvedDump"
} finally {
    Pop-Location
}
