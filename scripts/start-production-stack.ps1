param(
    [int]$Port = 8000,
    [int]$DockerTimeoutSeconds = 240,
    [int]$ServiceTimeoutSeconds = 180,
    [string]$VercelCliVersion = "58.1.0",
    [string]$ProductionUrl = "https://orcas-video.vercel.app"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $Root "frontend"
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "production-auto-start.log"
$UrlPath = Join-Path $RuntimeDir "public-backend-url.txt"
$SyncedUrlPath = Join-Path $RuntimeDir "vercel-api-url.txt"
$DockerDesktopPath = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
$CloudflareContainer = "orcas-cloudflare-tunnel"

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

function Write-AutoLog {
    param([string]$Message)

    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogPath -Value $line
    Write-Host $line
}

function Get-DockerCli {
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

$DockerCli = Get-DockerCli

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

    $match = & $DockerCli ps -a --filter "name=^/$Name$" --format "{{.Names}}"
    return [bool]$match
}

function Test-ContainerRunning {
    param([string]$Name)

    if (-not (Test-ContainerExists $Name)) {
        return $false
    }

    return (& $DockerCli inspect --format "{{.State.Running}}" $Name) -eq "true"
}

function Start-ExistingContainer {
    param(
        [string]$Name,
        [string]$Label,
        [bool]$Required = $false
    )

    if (-not (Test-ContainerExists $Name)) {
        if ($Required) {
            throw "$Label container is missing: $Name"
        }
        Write-AutoLog "$Label container is missing; skipping it."
        return
    }

    & $DockerCli update --restart unless-stopped $Name | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Could not set the restart policy for $Name."
    }

    if (-not (Test-ContainerRunning $Name)) {
        Write-AutoLog "Starting $Label container."
        & $DockerCli start $Name | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not start $Label container: $Name"
        }
    } else {
        Write-AutoLog "$Label container is already running."
    }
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
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 8
            if ($response.StatusCode -eq 200) {
                Write-AutoLog "$Label is ready at $Url."
                return
            }
        } catch {
            # The service or network may still be starting.
        }
        Start-Sleep -Seconds 3
    }

    throw "$Label was not ready after $TimeoutSeconds seconds."
}

function Start-ProductionContainers {
    Push-Location $Root
    try {
        if (-not (Test-ContainerExists "orcas-postgres")) {
            Write-AutoLog "PostgreSQL container is missing; creating it from Compose."
            & $DockerCli compose up -d postgres | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw "Could not create the PostgreSQL container."
            }
        }
        Start-ExistingContainer "orcas-postgres" "PostgreSQL" $true

        if (-not (Test-ContainerExists "orcas-backend")) {
            Write-AutoLog "Backend container is missing; creating it from Compose."
            & $DockerCli compose up -d backend | Out-Host
            if ($LASTEXITCODE -ne 0) {
                throw "Could not create the backend container."
            }
        }
        Start-ExistingContainer "orcas-backend" "backend" $true
    } finally {
        Pop-Location
    }

    Start-ExistingContainer "tiktok-scraper-api" "TikTok scraper"
    Start-ExistingContainer "marketplace-scraper-api" "marketplace scraper"
}

function Start-CloudflareTunnel {
    if (-not (Test-ContainerExists $CloudflareContainer)) {
        Write-AutoLog "Cloudflare tunnel container is missing; creating a new Quick Tunnel."
        & $DockerCli run -d `
            --name $CloudflareContainer `
            --restart unless-stopped `
            cloudflare/cloudflared:latest `
            tunnel --no-autoupdate --url "http://host.docker.internal:$Port" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create the Cloudflare tunnel container."
        }
    } else {
        Start-ExistingContainer $CloudflareContainer "Cloudflare tunnel" $true
    }
}

function Get-CloudflareTunnelUrl {
    param([int]$TimeoutSeconds = 90)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $logText = (& $DockerCli logs $CloudflareContainer 2>&1 | Out-String)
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

    throw "Cloudflare did not publish a Quick Tunnel URL after $TimeoutSeconds seconds."
}

function Test-ProductionBundleUsesUrl {
    param([string]$ApiUrl)

    try {
        $cacheBuster = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        $html = (Invoke-WebRequest `
            -Uri "$ProductionUrl/?auto_start_check=$cacheBuster" `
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
        Write-AutoLog "Could not verify the production bundle yet: $($_.Exception.Message)"
        return $false
    }
}

function Sync-VercelApiUrl {
    param([string]$ApiUrl)

    if (Test-ProductionBundleUsesUrl $ApiUrl) {
        Set-Content -Path $SyncedUrlPath -Value $ApiUrl
        Write-AutoLog "Vercel production already uses $ApiUrl."
        return
    }

    $npxCommand = Get-Command npx.cmd -ErrorAction SilentlyContinue
    if (-not $npxCommand) {
        throw "npx.cmd was not found; Vercel cannot be synchronized."
    }
    if (-not (Test-Path (Join-Path $FrontendDir ".vercel\project.json"))) {
        throw "The frontend directory is not linked to its Vercel project."
    }

    Write-AutoLog "Updating VITE_API_BASE on Vercel to $ApiUrl."
    Push-Location $FrontendDir
    try {
        $ApiUrl | & $npxCommand.Source `
            "--yes" `
            "vercel@$VercelCliVersion" `
            "env" `
            "update" `
            "VITE_API_BASE" `
            "production" `
            "--yes" | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Vercel environment variable update failed."
        }

        Write-AutoLog "Deploying the frontend to Vercel production."
        & $npxCommand.Source `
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
        if (Test-ProductionBundleUsesUrl $ApiUrl) {
            Set-Content -Path $SyncedUrlPath -Value $ApiUrl
            Write-AutoLog "Vercel production is synchronized with $ApiUrl."
            return
        }
        Start-Sleep -Seconds 5
    }

    throw "The Vercel production bundle did not use the new API URL after deployment."
}

Write-AutoLog "Starting ORCAS production recovery."

if (-not (Test-DockerReady)) {
    if (-not (Test-Path $DockerDesktopPath)) {
        throw "Docker Desktop was not found at $DockerDesktopPath."
    }

    Write-AutoLog "Docker engine is not ready; starting Docker Desktop."
    Start-Process -FilePath $DockerDesktopPath -WindowStyle Hidden | Out-Null
}

$dockerDeadline = (Get-Date).AddSeconds($DockerTimeoutSeconds)
while (-not (Test-DockerReady)) {
    if ((Get-Date) -gt $dockerDeadline) {
        throw "Docker engine was not ready after $DockerTimeoutSeconds seconds."
    }
    Start-Sleep -Seconds 3
}
Write-AutoLog "Docker engine is ready."

Start-ProductionContainers
Start-CloudflareTunnel

Wait-HttpReady "http://127.0.0.1:$Port/healthz" "Local backend" $ServiceTimeoutSeconds

$publicUrl = Get-CloudflareTunnelUrl
Wait-HttpReady "$publicUrl/healthz" "Public backend" $ServiceTimeoutSeconds
Set-Content -Path $UrlPath -Value $publicUrl
Write-AutoLog "Current public backend URL: $publicUrl"

Sync-VercelApiUrl $publicUrl
Wait-HttpReady $ProductionUrl "Production frontend" $ServiceTimeoutSeconds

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
    throw "Production CORS preflight validation failed."
}

Write-AutoLog "ORCAS production recovery completed successfully."
