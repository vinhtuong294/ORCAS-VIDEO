param(
    [string]$Domain = "",
    [int]$Port = 8000,
    [int]$DockerTimeoutSeconds = 240
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "auto-start.log"
$UrlPath = Join-Path $RuntimeDir "public-backend-url.txt"
$NgrokLogPath = Join-Path $RuntimeDir "ngrok.log"
$NgrokErrPath = Join-Path $RuntimeDir "ngrok.err.log"
$DockerDesktopPath = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
. "$PSScriptRoot\ngrok-path.ps1"

function Write-AutoLog {
    param([string]$Message)
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogPath -Value $line
    Write-Host $line
}

function Test-DockerReady {
    try {
        docker info *> $null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Start-PreservedContainer {
    param(
        [string]$Name,
        [string]$Label
    )

    $exists = docker ps -a --filter "name=^/$Name$" --format "{{.Names}}"
    if (-not $exists) {
        Write-AutoLog "$Label container is missing; skipping it."
        return $false
    }

    $running = docker inspect --format "{{.State.Running}}" $Name
    if ($running -ne "true") {
        Write-AutoLog "Starting preserved $Label container."
        docker start $Name | Out-Host
    } else {
        Write-AutoLog "$Label container is already running."
    }

    return $true
}

function Wait-ContainerHealthy {
    param(
        [string]$Name,
        [string]$Label,
        [int]$TimeoutSeconds = 180
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $status = docker inspect --format "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $Name
        if ($status -in @("healthy", "running")) {
            Write-AutoLog "$Label container is ready."
            return
        }
        Start-Sleep -Seconds 3
    }

    throw "$Label container was not ready after $TimeoutSeconds seconds."
}

function Wait-HttpReady {
    param(
        [string]$Url,
        [string]$Label,
        [int]$TimeoutSeconds = 180
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                Write-AutoLog "$Label is ready at $Url."
                return
            }
        } catch {
            # The service may still be booting or installing local dependencies.
        }
        Start-Sleep -Seconds 3
    }

    throw "$Label was not ready after $TimeoutSeconds seconds."
}

function Get-NgrokPublicUrl {
    try {
        $api = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 2
        $tunnel = @($api.tunnels) |
            Where-Object { $_.public_url -like "https://*" -and $_.config.addr -match ":?$Port$" } |
            Select-Object -First 1
        if (-not $tunnel) {
            $tunnel = @($api.tunnels) |
                Where-Object { $_.public_url -like "https://*" } |
                Select-Object -First 1
        }
        if ($tunnel) {
            return $tunnel.public_url.TrimEnd("/")
        }
    } catch {
        return $null
    }

    return $null
}

function Normalize-NgrokUrl {
    param([string]$Url)
    if (-not $Url) {
        return ""
    }

    $normalized = $Url.Trim().TrimEnd("/")
    if ($normalized -and $normalized -notmatch "^https?://") {
        $normalized = "https://$normalized"
    }

    return $normalized
}

function Stop-OrcasNgrok {
    $processes = Get-CimInstance Win32_Process -Filter "name='ngrok.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "* http *$Port*" }

    foreach ($process in $processes) {
        Write-AutoLog "Stopping existing ngrok process $($process.ProcessId)."
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Start-NgrokTunnel {
    $expectedUrl = Normalize-NgrokUrl $Domain
    $currentUrl = Normalize-NgrokUrl (Get-NgrokPublicUrl)

    if ($currentUrl) {
        if (-not $expectedUrl -or $currentUrl -eq $expectedUrl) {
            Write-AutoLog "ngrok tunnel is already running at $currentUrl."
            return $currentUrl
        }

        Write-AutoLog "Existing ngrok URL is $currentUrl, expected $expectedUrl. Restarting ngrok."
        Stop-OrcasNgrok
        Start-Sleep -Seconds 2
    }

    $ngrokPath = Get-NgrokPath
    if (-not $ngrokPath) {
        throw "ngrok CLI is not installed or was not found in PATH."
    }

    Remove-Item -Force -ErrorAction SilentlyContinue $NgrokLogPath, $NgrokErrPath

    $args = @("http", "$Port", "--log=stdout", "--log-format=logfmt")
    if ($expectedUrl) {
        $args += "--url=$expectedUrl"
    }

    Write-AutoLog "Starting ngrok tunnel for local port $Port."
    $process = Start-Process -FilePath $ngrokPath `
        -ArgumentList $args `
        -WorkingDirectory $Root `
        -RedirectStandardOutput $NgrokLogPath `
        -RedirectStandardError $NgrokErrPath `
        -WindowStyle Hidden `
        -PassThru

    for ($i = 1; $i -le 45; $i++) {
        $publicUrl = Normalize-NgrokUrl (Get-NgrokPublicUrl)
        if ($publicUrl) {
            return $publicUrl
        }

        if ($process.HasExited) {
            $errText = ""
            if (Test-Path $NgrokErrPath) {
                $errText = (Get-Content $NgrokErrPath -Tail 20) -join " "
            }
            throw "ngrok exited before producing a public URL. $errText"
        }

        Start-Sleep -Seconds 1
    }

    throw "ngrok did not expose a public URL after 45 seconds. Check $NgrokLogPath and $NgrokErrPath."
}

if (-not $Domain) {
    $envPath = Join-Path $Root ".env"
    if (Test-Path $envPath) {
        $domainLine = Get-Content $envPath | Where-Object { $_ -match "^NGROK_DOMAIN=" } | Select-Object -First 1
        if ($domainLine) {
            $Domain = ($domainLine -replace "^NGROK_DOMAIN=", "").Trim()
        }
    }
}

Write-AutoLog "Starting ORCAS stack."

if (-not (Test-DockerReady)) {
    if (Test-Path $DockerDesktopPath) {
        Write-AutoLog "Docker engine is not ready. Starting Docker Desktop."
        Start-Process -FilePath $DockerDesktopPath -WindowStyle Hidden | Out-Null
    } else {
        Write-AutoLog "Docker Desktop executable was not found at $DockerDesktopPath."
    }
}

$deadline = (Get-Date).AddSeconds($DockerTimeoutSeconds)
while (-not (Test-DockerReady)) {
    if ((Get-Date) -gt $deadline) {
        throw "Docker engine was not ready after $DockerTimeoutSeconds seconds."
    }
    Start-Sleep -Seconds 3
}
Write-AutoLog "Docker engine is ready."

Push-Location $Root
try {
    $postgresExists = docker ps -a --filter "name=^/orcas-postgres$" --format "{{.Names}}"
    if ($postgresExists) {
        $postgresRunning = docker inspect --format "{{.State.Running}}" orcas-postgres
        if ($postgresRunning -ne "true") {
            Write-AutoLog "Starting preserved PostgreSQL container."
            docker start orcas-postgres | Out-Host
        } else {
            Write-AutoLog "PostgreSQL container is already running."
        }
    } else {
        Write-AutoLog "PostgreSQL container is missing. Creating it from Compose."
        docker compose up -d postgres | Out-Host
    }

    $backendExists = docker ps -a --filter "name=^/orcas-backend$" --format "{{.Names}}"
    if ($backendExists) {
        $backendRunning = docker inspect --format "{{.State.Running}}" orcas-backend
        if ($backendRunning -ne "true") {
            Write-AutoLog "Starting preserved production backend container."
            docker start orcas-backend | Out-Host
        } else {
            Write-AutoLog "Production backend container is already running."
        }
    } else {
        Write-AutoLog "Production backend container is missing. Creating the configured release from Compose."
        docker compose up -d backend | Out-Host
    }
} finally {
    Pop-Location
}

for ($i = 1; $i -le 60; $i++) {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 3
        if ($health.status -eq "ok") {
            Write-AutoLog "Backend local health is ok."
            break
        }
    } catch {
        if ($i -eq 60) {
            throw "Backend local health check failed after 60 attempts."
        }
    }
    Start-Sleep -Seconds 2
}

$publicUrl = Start-NgrokTunnel

Set-Content -Path $UrlPath -Value $publicUrl
Write-AutoLog "Public backend URL: $publicUrl"

$publicHealth = Invoke-RestMethod -Uri "$publicUrl/healthz" -Headers @{ "ngrok-skip-browser-warning" = "1" } -TimeoutSec 15
if ($publicHealth.status -ne "ok") {
    throw "Public backend health check did not return ok."
}

Write-AutoLog "Public backend health is ok."

try {
    $devDatabaseStarted = Start-PreservedContainer "orcas-postgres-dev" "development PostgreSQL"
    if ($devDatabaseStarted) {
        Wait-ContainerHealthy "orcas-postgres-dev" "Development PostgreSQL"
    }

    $devBackendStarted = Start-PreservedContainer "orcas-backend-dev" "development backend"
    $devFrontendStarted = Start-PreservedContainer "orcas-frontend-dev" "development frontend"
    $tempBackendStarted = Start-PreservedContainer "orcas-backend-temp" "temporary backend"

    if ($devBackendStarted) {
        Wait-HttpReady "http://127.0.0.1:18000/healthz" "Development backend"
    }
    if ($devFrontendStarted) {
        Wait-HttpReady "http://127.0.0.1:5173" "Development frontend"
    }
    if ($tempBackendStarted) {
        Wait-HttpReady "http://127.0.0.1:8001/healthz" "Temporary backend"
    }
} catch {
    Write-AutoLog "Local development/temp startup warning: $($_.Exception.Message)"
}

Write-AutoLog "ORCAS stack is ready."
