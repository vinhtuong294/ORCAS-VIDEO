param(
    [string]$DumpPath = "",
    [switch]$ResetDatabase
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$baseCompose = Join-Path $root "docker-compose.yml"
$devCompose = Join-Path $root "docker-compose.dev.yml"
$envFile = Join-Path $root ".env"
$envExample = Join-Path $root ".env.example"
$composeArgs = @("compose", "-f", $baseCompose, "-f", $devCompose)

function Assert-NativeCommand([string]$message) {
    if ($LASTEXITCODE -ne 0) {
        throw $message
    }
}

function Get-EnvValue([string]$name, [string]$defaultValue) {
    $processValue = [Environment]::GetEnvironmentVariable($name, "Process")
    if ($processValue) {
        return $processValue
    }

    if (-not (Test-Path -LiteralPath $envFile)) {
        return $defaultValue
    }

    $line = Get-Content -LiteralPath $envFile |
        Where-Object { $_ -match "^\s*$([regex]::Escape($name))\s*=" } |
        Select-Object -Last 1
    if (-not $line) {
        return $defaultValue
    }

    return ($line -split "=", 2)[1].Trim()
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker Desktop is required and docker must be available in PATH."
}

docker info *> $null
Assert-NativeCommand "Docker Desktop is not running."

if (-not (Test-Path -LiteralPath $envFile)) {
    Copy-Item -LiteralPath $envExample -Destination $envFile
    Write-Host "Created .env from .env.example" -ForegroundColor Green
}

$resolvedDump = $null
if ($DumpPath) {
    $resolvedDump = Resolve-Path -LiteralPath $DumpPath -ErrorAction Stop
    if (-not $ResetDatabase) {
        throw "Restoring a dump replaces local development data. Re-run with -ResetDatabase."
    }
}

Push-Location $root
try {
    if ($ResetDatabase) {
        docker @composeArgs down -v --remove-orphans
        Assert-NativeCommand "Could not reset the development Docker stack."
    }

    docker @composeArgs up -d postgres
    Assert-NativeCommand "Could not start the development PostgreSQL container."

    $postgresReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $health = docker inspect --format "{{.State.Health.Status}}" orcas-postgres-dev 2>$null
        if ($LASTEXITCODE -eq 0 -and $health -eq "healthy") {
            $postgresReady = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $postgresReady) {
        throw "Development PostgreSQL did not become healthy."
    }

    if ($resolvedDump) {
        $dbUser = Get-EnvValue "POSTGRES_USER" "orcas_user"
        $dbName = Get-EnvValue "POSTGRES_DB" "orcas_prod"
        docker cp $resolvedDump.Path "orcas-postgres-dev:/tmp/orcas-dev.dump"
        Assert-NativeCommand "Could not copy the development dump into PostgreSQL."

        docker exec orcas-postgres-dev pg_restore `
            -U $dbUser -d $dbName --clean --if-exists --no-owner --no-acl `
            /tmp/orcas-dev.dump
        Assert-NativeCommand "Could not restore the development dump."

        docker exec orcas-postgres-dev rm -f /tmp/orcas-dev.dump
        Assert-NativeCommand "Could not remove the temporary dump from PostgreSQL."
        Write-Host "Restored development data." -ForegroundColor Green
    }

    docker @composeArgs up -d --build
    Assert-NativeCommand "Could not start the development stack."

    $backendPort = Get-EnvValue "BACKEND_HOST_PORT" "8000"
    $frontendPort = Get-EnvValue "FRONTEND_HOST_PORT" "5173"
    $backendReady = $false
    for ($attempt = 0; $attempt -lt 45; $attempt++) {
        try {
            Invoke-RestMethod -Uri "http://127.0.0.1:$backendPort/healthz" -TimeoutSec 2 | Out-Null
            $backendReady = $true
            break
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $backendReady) {
        throw "Backend did not become healthy. Run docker compose logs backend for details."
    }

    Write-Host ""
    Write-Host "ORCAS development stack is ready." -ForegroundColor Green
    Write-Host "Frontend: http://127.0.0.1:$frontendPort"
    Write-Host "Backend:  http://127.0.0.1:$backendPort"
    if ($resolvedDump) {
        Write-Host "Admin:    devadmin / DevOnly@123"
        Write-Host "Seller:   seller01 / DevOnly@123"
    } else {
        Write-Warning "No development dump was restored, so demo accounts may not exist."
    }
    Write-Host ""
    Write-Host "Backend and frontend source folders are mounted with automatic reload."
} finally {
    Pop-Location
}
