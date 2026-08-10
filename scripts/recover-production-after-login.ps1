param(
    [int]$Port = 8000,
    [int]$DockerTimeoutSeconds = 240,
    [int]$ServiceTimeoutSeconds = 180,
    [string]$ProductionUrl = "https://orcas-video.vercel.app",
    [string]$VercelCliVersion = "58.1.0"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $Root "frontend"
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "production-auto-start.log"
$PublicUrlPath = Join-Path $RuntimeDir "public-backend-url.txt"
$SyncedUrlPath = Join-Path $RuntimeDir "vercel-api-url.txt"
$DockerDesktopPath = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
$TunnelContainer = "orcas-cloudflare-tunnel"

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

function Write-RecoveryLog {
    param([string]$Message)

    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogPath -Value $line
    Write-Host $line
}

function Resolve-DockerCli {
    $command = Get-Command docker.exe -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }

    $fallback = "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe"
    if (Test-Path $fallback) {
        return $fallback
    }

    throw "Docker CLI was not found."
}

$DockerCli = Resolve-DockerCli

function Test-DockerReady {
    try {
        & $DockerCli info *> $null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Test-ContainerExists {
    param([string]$Name)

    return [bool](& $DockerCli ps -a --filter "name=^/$Name$" --format "{{.Names}}")
}

function Test-ContainerRunning {
    param([string]$Name)

    if (-not (Test-ContainerExists $Name)) {
        return $false
    }
    return (& $DockerCli inspect --format "{{.State.Running}}" $Name) -eq "true"
}

function Start-Container {
    param(
        [string]$Name,
        [string]$Label,
        [bool]$Required = $false
    )

    if (-not (Test-ContainerExists $Name)) {
        if ($Required) {
            throw "$Label container is missing: $Name"
        }
        Write-RecoveryLog "$Label container is missing; skipping it."
        return
    }

    & $DockerCli update --restart unless-stopped $Name | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Could not set restart policy for $Name."
    }

    if (-not (Test-ContainerRunning $Name)) {
        Write-RecoveryLog "Starting $Label container."
        & $DockerCli start $Name | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not start $Label container."
        }
    } else {
        Write-RecoveryLog "$Label container is already running."
    }
}

function Wait-Url {
    param(
        [string]$Url,
        [string]$Label,
        [int]$TimeoutSeconds
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 8
            if ($response.StatusCode -eq 200) {
                Write-RecoveryLog "$Label is ready at $Url."
                return
            }
        } catch {
            # Startup and network readiness are retried until the deadline.
        }
        Start-Sleep -Seconds 3
    }

    throw "$Label was not ready after $TimeoutSeconds seconds."
}

function Get-CurrentTunnelUrl {
    param([int]$TimeoutSeconds = 90)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $savedPreference = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            $logText = (& $DockerCli logs $TunnelContainer 2>&1 | Out-String)
        } finally {
            $ErrorActionPreference = $savedPreference
        }

        $matches = [regex]::Matches(
            $logText,
            "https://[-a-z0-9]+\.trycloudflare\.com",
            [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
        )
        if ($matches.Count -gt 0) {
            return $matches[$matches.Count - 1].Value.TrimEnd("/")
        }
        Start-Sleep -Seconds 2
    }

    throw "Cloudflare did not publish a Quick Tunnel URL."
}

function Test-ProductionBundle {
    param([string]$ApiUrl)

    try {
        $stamp = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        $html = (Invoke-WebRequest `
            -Uri "$ProductionUrl/?recovery_check=$stamp" `
            -UseBasicParsing `
            -TimeoutSec 20).Content
        $assetPath = [regex]::Match($html, 'src="([^"]+\.js)"').Groups[1].Value
        if (-not $assetPath) {
            return $false
        }

        $assetUrl = if ($assetPath -match "^https?://") {
            $assetPath
        } else {
            "$($ProductionUrl.TrimEnd('/'))$assetPath"
        }
        $bundle = (Invoke-WebRequest -Uri $assetUrl -UseBasicParsing -TimeoutSec 40).Content
        return $bundle.Contains($ApiUrl)
    } catch {
        Write-RecoveryLog "Production bundle check is not ready: $($_.Exception.Message)"
        return $false
    }
}

function Sync-Vercel {
    param([string]$ApiUrl)

    if (Test-ProductionBundle $ApiUrl) {
        Set-Content -Path $SyncedUrlPath -Value $ApiUrl
        Write-RecoveryLog "Vercel production already uses $ApiUrl."
        return
    }

    $npx = Get-Command npx.cmd -ErrorAction SilentlyContinue
    if (-not $npx) {
        throw "npx.cmd was not found."
    }
    if (-not (Test-Path (Join-Path $FrontendDir ".vercel\project.json"))) {
        throw "The frontend directory is not linked to Vercel."
    }

    Push-Location $FrontendDir
    try {
        Write-RecoveryLog "Updating VITE_API_BASE to $ApiUrl."
        $ApiUrl | & $npx.Source `
            "--yes" `
            "vercel@$VercelCliVersion" `
            "env" `
            "update" `
            "VITE_API_BASE" `
            "production" `
            "--yes" | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Vercel environment update failed."
        }

        Write-RecoveryLog "Deploying Vercel production."
        & $npx.Source `
            "--yes" `
            "vercel@$VercelCliVersion" `
            "deploy" `
            "--prod" `
            "--yes" | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Vercel production deployment failed."
        }
    } finally {
        Pop-Location
    }

    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline) {
        if (Test-ProductionBundle $ApiUrl) {
            Set-Content -Path $SyncedUrlPath -Value $ApiUrl
            Write-RecoveryLog "Vercel production is synchronized."
            return
        }
        Start-Sleep -Seconds 5
    }

    throw "Vercel did not publish the new API URL within three minutes."
}

Write-RecoveryLog "Starting ORCAS production recovery."

if (-not (Test-DockerReady)) {
    if (-not (Test-Path $DockerDesktopPath)) {
        throw "Docker Desktop was not found at $DockerDesktopPath."
    }
    Write-RecoveryLog "Starting Docker Desktop."
    Start-Process -FilePath $DockerDesktopPath -WindowStyle Hidden | Out-Null
}

$dockerDeadline = (Get-Date).AddSeconds($DockerTimeoutSeconds)
while (-not (Test-DockerReady)) {
    if ((Get-Date) -gt $dockerDeadline) {
        throw "Docker engine was not ready after $DockerTimeoutSeconds seconds."
    }
    Start-Sleep -Seconds 3
}
Write-RecoveryLog "Docker engine is ready."

Push-Location $Root
try {
    if (-not (Test-ContainerExists "orcas-postgres")) {
        & $DockerCli compose up -d postgres | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create PostgreSQL from Compose."
        }
    }
    Start-Container "orcas-postgres" "PostgreSQL" $true

    if (-not (Test-ContainerExists "orcas-backend")) {
        & $DockerCli compose up -d backend | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create backend from Compose."
        }
    }
    Start-Container "orcas-backend" "backend" $true
} finally {
    Pop-Location
}

Start-Container "tiktok-scraper-api" "TikTok scraper"
Start-Container "marketplace-scraper-api" "marketplace scraper"

if (-not (Test-ContainerExists $TunnelContainer)) {
    Write-RecoveryLog "Creating Cloudflare Quick Tunnel."
    & $DockerCli run -d `
        --name $TunnelContainer `
        --restart unless-stopped `
        cloudflare/cloudflared:latest `
        tunnel --no-autoupdate --url "http://host.docker.internal:$Port" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create Cloudflare tunnel."
    }
} else {
    Start-Container $TunnelContainer "Cloudflare tunnel" $true
}

Wait-Url "http://127.0.0.1:$Port/healthz" "Local backend" $ServiceTimeoutSeconds

$publicUrl = Get-CurrentTunnelUrl
Wait-Url "$publicUrl/healthz" "Public backend" $ServiceTimeoutSeconds
Set-Content -Path $PublicUrlPath -Value $publicUrl
Write-RecoveryLog "Current public backend URL: $publicUrl"

Sync-Vercel $publicUrl
Wait-Url $ProductionUrl "Production frontend" $ServiceTimeoutSeconds

$preflight = Invoke-WebRequest `
    -Uri "$publicUrl/auth/login" `
    -Method Options `
    -Headers @{
        Origin = $ProductionUrl
        "Access-Control-Request-Method" = "POST"
        "Access-Control-Request-Headers" = "content-type"
    } `
    -UseBasicParsing `
    -TimeoutSec 20

if (
    $preflight.StatusCode -ne 200 -or
    $preflight.Headers["Access-Control-Allow-Origin"] -ne $ProductionUrl
) {
    throw "Production CORS validation failed."
}

Write-RecoveryLog "ORCAS production recovery completed successfully."
