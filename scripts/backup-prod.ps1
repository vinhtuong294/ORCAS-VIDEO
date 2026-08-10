param(
    [string]$Database = "",
    [string]$User = "",
    [string]$Container = "orcas-postgres",
    [string]$BackupDirectory = "",
    [int]$RetentionDays = 0
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "database-backup.log"
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

function Write-BackupLog {
    param([string]$Message)

    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -LiteralPath $LogPath -Value $line
    Write-Host $line
}

function Resolve-DockerCli {
    $command = Get-Command docker.exe -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $fallback = "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe"
    if (Test-Path -LiteralPath $fallback) {
        return $fallback
    }

    throw "Docker CLI was not found."
}

$DockerCli = Resolve-DockerCli

if (-not $BackupDirectory) {
    $BackupDirectory = $env:ORCAS_BACKUP_DIR
}
if (-not $BackupDirectory) {
    $repoDrive = [IO.Path]::GetPathRoot($Root)
    $BackupDirectory = Join-Path $repoDrive "ORCAS_BACKUPS\Database"
}

if ($RetentionDays -le 0 -and $env:ORCAS_BACKUP_RETENTION_DAYS -match '^\d+$') {
    $RetentionDays = [int]$env:ORCAS_BACKUP_RETENTION_DAYS
}
if ($RetentionDays -le 0) {
    $RetentionDays = 14
}

$BackupDirectory = [IO.Path]::GetFullPath($BackupDirectory)
$backupRoot = [IO.Path]::GetPathRoot($BackupDirectory)
if ($BackupDirectory.TrimEnd("\") -eq $backupRoot.TrimEnd("\")) {
    throw "The backup directory cannot be a drive root."
}
New-Item -ItemType Directory -Force -Path $BackupDirectory | Out-Null

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupPath = ""
$ContainerPath = ""

Push-Location $Root
try {
    Write-BackupLog "Starting PostgreSQL backup."

    $existingContainer = & $DockerCli ps -a --filter "name=^/${Container}$" --format "{{.Names}}"
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to inspect PostgreSQL container $Container."
    }

    if ($existingContainer) {
        $runningContainer = & $DockerCli ps --filter "name=^/${Container}$" --format "{{.Names}}"
        if (-not $runningContainer) {
            & $DockerCli start $Container | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Unable to start PostgreSQL container $Container."
            }
        }
    } else {
        & $DockerCli compose up -d postgres | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Unable to create PostgreSQL container $Container."
        }
    }

    if (-not $Database) {
        $Database = (& $DockerCli exec $Container printenv POSTGRES_DB).Trim()
    }
    if (-not $User) {
        $User = (& $DockerCli exec $Container printenv POSTGRES_USER).Trim()
    }
    if (-not $Database -or -not $User) {
        throw "Could not resolve PostgreSQL database name and user from the container."
    }

    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        & $DockerCli exec $Container pg_isready -U $User -d $Database *> $null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) {
        throw "PostgreSQL database did not become ready."
    }

    $safeDatabase = $Database -replace '[^a-zA-Z0-9_.-]', '_'
    $BackupName = "${safeDatabase}_${Timestamp}.dump"
    $BackupPath = Join-Path $BackupDirectory $BackupName
    $ContainerPath = "/tmp/$BackupName"

    & $DockerCli exec $Container pg_dump -U $User -d $Database -Fc -f $ContainerPath
    if ($LASTEXITCODE -ne 0) {
        throw "pg_dump failed."
    }

    & $DockerCli exec $Container pg_restore --list $ContainerPath *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "The database dump failed validation inside PostgreSQL."
    }

    & $DockerCli cp "${Container}:$ContainerPath" $BackupPath | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to copy the database dump from the container."
    }

    $backupFile = Get-Item -LiteralPath $BackupPath
    if ($backupFile.Length -le 0) {
        throw "The database backup file is empty."
    }

    $cutoff = (Get-Date).AddDays(-$RetentionDays)
    $expired = Get-ChildItem -LiteralPath $BackupDirectory -File -Filter "*.dump" |
        Where-Object { $_.LastWriteTime -lt $cutoff }
    foreach ($file in $expired) {
        Remove-Item -LiteralPath $file.FullName -Force
        Write-BackupLog "Removed expired backup: $($file.Name)"
    }

    Write-BackupLog "Backup completed: $BackupPath ($($backupFile.Length) bytes)."
    exit 0
} catch {
    Write-BackupLog "ERROR: $($_.Exception.Message)"
    exit 1
} finally {
    if ($ContainerPath) {
        & $DockerCli exec $Container rm -f $ContainerPath 2> $null | Out-Null
    }
    Pop-Location
}
