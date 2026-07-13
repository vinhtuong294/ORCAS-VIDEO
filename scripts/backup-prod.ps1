param(
    [string]$Database = "orcas_prod",
    [string]$User = "orcas_user",
    [string]$Container = "orcas-postgres"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$BackupDir = Join-Path $Root "backups"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupName = "${Database}_${Timestamp}.dump"
$BackupPath = Join-Path $BackupDir $BackupName
$ContainerPath = "/tmp/$BackupName"

Push-Location $Root
try {
    $ExistingContainer = docker ps -a --filter "name=^/${Container}$" --format "{{.Names}}"
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to inspect PostgreSQL container $Container"
    }
    if ($ExistingContainer) {
        $RunningContainer = docker ps --filter "name=^/${Container}$" --format "{{.Names}}"
        if (-not $RunningContainer) {
            docker start $Container | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw "Unable to start PostgreSQL container $Container"
            }
        }
    } else {
        docker compose up -d postgres | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Unable to create PostgreSQL container $Container"
        }
    }

    $Ready = $false
    for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
        docker exec $Container pg_isready -U $User -d $Database *> $null
        if ($LASTEXITCODE -eq 0) {
            $Ready = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $Ready) {
        throw "PostgreSQL database $Database did not become ready"
    }

    docker exec $Container pg_dump -U $User -d $Database -Fc -f $ContainerPath | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump failed for database $Database"
    }
    docker cp "${Container}:$ContainerPath" $BackupPath | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to copy database backup from container"
    }
    if (-not (Test-Path -LiteralPath $BackupPath) -or (Get-Item -LiteralPath $BackupPath).Length -le 0) {
        throw "Database backup is empty"
    }
    Write-Host "Backup created: $BackupPath"
} finally {
    docker exec $Container rm -f $ContainerPath 2> $null | Out-Null
    Pop-Location
}
