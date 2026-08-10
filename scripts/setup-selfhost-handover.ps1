[CmdletBinding()]
param(
    [ValidateSet("Install", "Start", "Stop", "Status")]
    [string]$Mode = "Install",
    [string]$TikTokScraperPath = "",
    [string]$MarketplaceScraperPath = "",
    [switch]$IncludeMarketplace,
    [string]$RestoreDump = "",
    [switch]$ForceRestore,
    [switch]$Rebuild,
    [ValidateSet("Vercel", "SelfHost", "None")]
    [string]$FrontendMode = "Vercel",
    [string]$PublicApiUrl = "",
    [string]$FrontendBindAddress = "127.0.0.1",
    [int]$FrontendPort = 8080,
    [switch]$RegisterAutomation
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Parent = Split-Path -Parent $Root
$OrcasEnvFile = Join-Path $Root ".env"
$OrcasEnvExample = Join-Path $Root ".env.example"
$FrontendDir = Join-Path $Root "frontend"
$RuntimeDir = Join-Path $Root ".runtime"
$ScraperDataPath = Join-Path $RuntimeDir "tiktok-scraper-data"
$ComposeProject = "orcasvideo"
$BackendImage = "orcasvideo-backend:selfhost"
$TikTokImage = "tiktok-scraper-api:selfhost"
$MarketplaceImage = "marketplace-scraper-api:selfhost"

if (-not $TikTokScraperPath) {
    $TikTokScraperPath = Join-Path $Parent "tiktok-scraper"
}
if (-not $MarketplaceScraperPath) {
    $MarketplaceScraperPath = Join-Path $Parent "marketplace-scraper-api"
}

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Assert-LastExit {
    param([string]$Action)
    if ($LASTEXITCODE -ne 0) {
        throw "$Action failed with exit code $LASTEXITCODE."
    }
}

function Invoke-Docker {
    param([string[]]$Arguments, [string]$Action = "Docker command")
    & docker @Arguments | Out-Host
    Assert-LastExit $Action
}

function Test-ContainerExists {
    param([string]$Name)
    $match = & docker ps -a --filter "name=^/$Name$" --format "{{.Names}}"
    Assert-LastExit "Inspect container $Name"
    return [bool]$match
}

function Test-ContainerRunning {
    param([string]$Name)
    if (-not (Test-ContainerExists $Name)) {
        return $false
    }
    return (& docker inspect --format "{{.State.Running}}" $Name) -eq "true"
}

function Test-ImageExists {
    param([string]$Name)
    & docker image inspect $Name *> $null
    return $LASTEXITCODE -eq 0
}

function Wait-ContainerReady {
    param(
        [string]$Name,
        [int]$TimeoutSeconds = 180
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $status = & docker inspect --format "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" $Name
            if ($status -in @("healthy", "running")) {
                return
            }
            if ($status -eq "unhealthy") {
                throw "$Name is unhealthy."
            }
        } catch {
            # The container may still be starting.
        }
        Start-Sleep -Seconds 3
    }
    throw "$Name did not become ready after $TimeoutSeconds seconds."
}

function Wait-Http {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 180
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 8
            if ($response.StatusCode -eq 200) {
                return
            }
        } catch {
            # The service may still be starting.
        }
        Start-Sleep -Seconds 3
    }
    throw "Health check failed: $Url"
}

function Read-EnvFile {
    param([string]$Path)
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith("#") -or -not $trimmed.Contains("=")) {
            continue
        }
        $parts = $trimmed.Split("=", 2)
        $value = $parts[1].Trim()
        if (
            $value.Length -ge 2 -and
            (($value.StartsWith('"') -and $value.EndsWith('"')) -or
             ($value.StartsWith("'") -and $value.EndsWith("'")))
        ) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $values[$parts[0].Trim()] = $value
    }
    return $values
}

function Test-Placeholder {
    param([string]$Value)
    if (-not $Value) {
        return $true
    }
    return $Value -match '(?i)(replace-with|your-|example\.com|change[-_ ]?me|<.+>|orcas_password)'
}

function Require-EnvValue {
    param(
        [hashtable]$Values,
        [string]$Name,
        [int]$MinimumLength = 1
    )
    $value = [string]$Values[$Name]
    if ((Test-Placeholder $value) -or $value.Length -lt $MinimumLength) {
        throw "Set a real value for $Name in the corresponding .env file."
    }
    return $value
}

function Ensure-EnvFile {
    param(
        [string]$Path,
        [string]$ExamplePath,
        [string]$Label
    )
    if (Test-Path -LiteralPath $Path) {
        return $true
    }
    if (-not (Test-Path -LiteralPath $ExamplePath)) {
        throw "$Label environment example was not found: $ExamplePath"
    }
    Copy-Item -LiteralPath $ExamplePath -Destination $Path
    Write-Warning "Created $Path from the example. Fill its real secrets, then run Install again."
    return $false
}

function Get-ComposeBaseArguments {
    return @(
        "compose",
        "--project-name", $ComposeProject,
        "--env-file", $OrcasEnvFile
    )
}

function Invoke-Compose {
    param([string[]]$Arguments, [string]$Action)
    $allArguments = @(Get-ComposeBaseArguments) + $Arguments
    Invoke-Docker -Arguments $allArguments -Action $Action
}

function Remove-ContainerForRebuild {
    param([string]$Name)
    if ($Rebuild -and (Test-ContainerExists $Name)) {
        Invoke-Docker -Arguments @("rm", "-f", $Name) -Action "Replace container $Name"
    }
}

function Show-Status {
    Write-Step "Container status"
    & docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Status}}' | Out-Host
    Assert-LastExit "List containers"

    $checks = @(
        @{ Name = "ORCAS backend"; Url = "http://127.0.0.1:8000/healthz" },
        @{ Name = "TikTok Scraper"; Url = "http://127.0.0.1:3000/healthz" }
    )
    if ($IncludeMarketplace) {
        $checks += @{ Name = "Marketplace Scraper"; Url = "http://127.0.0.1:3101/healthz" }
    }
    if ($FrontendMode -eq "SelfHost") {
        $checks += @{ Name = "ORCAS frontend"; Url = "http://127.0.0.1:$FrontendPort" }
    }

    foreach ($check in $checks) {
        try {
            $response = Invoke-WebRequest -Uri $check.Url -UseBasicParsing -TimeoutSec 8
            Write-Host ("[OK] {0}: HTTP {1}" -f $check.Name, $response.StatusCode) -ForegroundColor Green
        } catch {
            Write-Host ("[FAIL] {0}: {1}" -f $check.Name, $_.Exception.Message) -ForegroundColor Red
        }
    }
}

if (-not (Get-Command docker.exe -ErrorAction SilentlyContinue)) {
    throw "Docker CLI was not found. Install Docker Desktop first."
}
& docker info *> $null
Assert-LastExit "Connect to Docker engine"

$env:COMPOSE_PROJECT_NAME = $ComposeProject

if ($Mode -eq "Status") {
    Show-Status
    exit 0
}

if ($Mode -eq "Stop") {
    Write-Step "Stopping the self-hosted stack without deleting data"
    foreach ($name in @(
        "orcas-frontend",
        "orcas-cloudflare-tunnel",
        "marketplace-scraper-api",
        "tiktok-scraper-api",
        "orcas-backend",
        "orcas-postgres"
    )) {
        if (Test-ContainerRunning $name) {
            Invoke-Docker -Arguments @("stop", $name) -Action "Stop $name"
        }
    }
    exit 0
}

if ($Mode -eq "Start") {
    if (-not (Test-Path -LiteralPath $OrcasEnvFile)) {
        throw "Missing $OrcasEnvFile. Run Install first."
    }
    Write-Step "Starting PostgreSQL"
    Invoke-Compose -Arguments @("up", "-d", "postgres") -Action "Start PostgreSQL"
    foreach ($name in @(
        "tiktok-scraper-api",
        "marketplace-scraper-api"
    )) {
        if ((Test-ContainerExists $name) -and -not (Test-ContainerRunning $name)) {
            Invoke-Docker -Arguments @("start", $name) -Action "Start $name"
        }
    }
    Write-Step "Starting ORCAS backend"
    Invoke-Compose -Arguments @("up", "-d", "backend") -Action "Start ORCAS backend"
    foreach ($name in @("orcas-frontend", "orcas-cloudflare-tunnel")) {
        if ((Test-ContainerExists $name) -and -not (Test-ContainerRunning $name)) {
            Invoke-Docker -Arguments @("start", $name) -Action "Start $name"
        }
    }
    Wait-Http -Url "http://127.0.0.1:8000/healthz"
    Show-Status
    exit 0
}

Write-Step "Validating source folders and environment files"
if (-not (Test-Path -LiteralPath (Join-Path $TikTokScraperPath "Dockerfile"))) {
    throw "TikTok Scraper source was not found. Pass -TikTokScraperPath. Expected: $TikTokScraperPath"
}

$orcasEnvReady = Ensure-EnvFile -Path $OrcasEnvFile -ExamplePath $OrcasEnvExample -Label "ORCAS"
$scraperEnvFile = Join-Path $TikTokScraperPath ".env"
$scraperEnvReady = Ensure-EnvFile -Path $scraperEnvFile -ExamplePath (Join-Path $TikTokScraperPath ".env.example") -Label "TikTok Scraper"
if (-not $orcasEnvReady -or -not $scraperEnvReady) {
    exit 2
}

$orcasEnv = Read-EnvFile $OrcasEnvFile
$scraperEnv = Read-EnvFile $scraperEnvFile

[void](Require-EnvValue $orcasEnv "POSTGRES_USER")
[void](Require-EnvValue $orcasEnv "POSTGRES_DB")
[void](Require-EnvValue $orcasEnv "APP_DB_USER")
[void](Require-EnvValue $orcasEnv "POSTGRES_PASSWORD" 16)
[void](Require-EnvValue $orcasEnv "APP_DB_PASSWORD" 16)
[void](Require-EnvValue $orcasEnv "SECRET_KEY" 32)
$backendApiKey = Require-EnvValue $orcasEnv "TIKTOK_SCRAPER_API_KEY" 24
$scraperApiKey = Require-EnvValue $scraperEnv "API_KEY" 24
[void](Require-EnvValue $scraperEnv "TIKTOK_PROXY_HOST")
[void](Require-EnvValue $scraperEnv "TIKTOK_PROXY_PORT")
[void](Require-EnvValue $scraperEnv "TIKTOK_PROXY_USERNAME")
[void](Require-EnvValue $scraperEnv "TIKTOK_PROXY_PASSWORD")

if ($backendApiKey -cne $scraperApiKey) {
    throw "TIKTOK_SCRAPER_API_KEY in ORCAS .env must exactly match API_KEY in TikTok Scraper .env."
}
if ([string]$orcasEnv["TIKTOK_SCRAPER_BASE_URL"] -ne "http://tiktok-scraper-api:3000") {
    throw "Set TIKTOK_SCRAPER_BASE_URL=http://tiktok-scraper-api:3000 in ORCAS .env for self-hosting."
}
if (Test-Placeholder ([string]$orcasEnv["BACKEND_IMAGE"])) {
    throw "Set BACKEND_IMAGE=orcasvideo-backend:selfhost in ORCAS .env."
}

New-Item -ItemType Directory -Force -Path $RuntimeDir, $ScraperDataPath | Out-Null
$cookieFile = Join-Path $ScraperDataPath "cookies.json"
if (
    -not (Test-Path -LiteralPath $cookieFile) -and
    -not [string]$scraperEnv["TIKTOK_COOKIES_JSON"] -and
    -not [string]$scraperEnv["TIKTOK_COOKIES_B64"]
) {
    Write-Warning "No TikTok cookie was found. Put cookies.json in $ScraperDataPath or set TIKTOK_COOKIES_B64."
}

$env:BACKEND_IMAGE = $BackendImage
$env:TIKTOK_SCRAPER_BASE_URL = "http://tiktok-scraper-api:3000"
$env:TIKTOK_SCRAPER_API_KEY = $scraperApiKey

Write-Step "Starting PostgreSQL"
Invoke-Compose -Arguments @("up", "-d", "postgres") -Action "Start PostgreSQL"
Wait-ContainerReady -Name "orcas-postgres"

if ($RestoreDump) {
    if (-not $ForceRestore) {
        throw "Restore overwrites production data. Add -ForceRestore after verifying the dump."
    }
    $resolvedDump = (Resolve-Path -LiteralPath $RestoreDump).Path
    Write-Step "Restoring PostgreSQL from $resolvedDump"
    & (Join-Path $PSScriptRoot "restore-prod.ps1") -DumpPath $resolvedDump -Database ([string]$orcasEnv["POSTGRES_DB"]) -User ([string]$orcasEnv["POSTGRES_USER"]) -Force
    if ($LASTEXITCODE -ne 0) {
        throw "Database restore failed."
    }
}

Write-Step "Building and starting TikTok Scraper"
if ($Rebuild -or -not (Test-ImageExists $TikTokImage)) {
    Invoke-Docker -Arguments @("build", "-t", $TikTokImage, $TikTokScraperPath) -Action "Build TikTok Scraper"
}
Remove-ContainerForRebuild "tiktok-scraper-api"
if (-not (Test-ContainerExists "tiktok-scraper-api")) {
    $mount = "type=bind,source=$([IO.Path]::GetFullPath($ScraperDataPath)),target=/data"
    Invoke-Docker -Arguments @(
        "run", "-d",
        "--name", "tiktok-scraper-api",
        "--restart", "unless-stopped",
        "--network", "$($ComposeProject)_default",
        "--env-file", $scraperEnvFile,
        "-e", "PORT=3000",
        "-e", "TIKTOK_COOKIES_PATH=/data/cookies.json",
        "-e", "TIKTOK_CHANNEL_HISTORY_DIR=/data/channel-history",
        "-e", "TIKTOK_CHANNEL_SCHEDULER_ENABLED=false",
        "-p", "127.0.0.1:3000:3000",
        "--mount", $mount,
        $TikTokImage
    ) -Action "Create TikTok Scraper container"
} elseif (-not (Test-ContainerRunning "tiktok-scraper-api")) {
    Invoke-Docker -Arguments @("start", "tiktok-scraper-api") -Action "Start TikTok Scraper"
}
Wait-Http -Url "http://127.0.0.1:3000/healthz"

Write-Step "Building and starting ORCAS backend"
Invoke-Compose -Arguments @("build", "backend") -Action "Build ORCAS backend"
Invoke-Compose -Arguments @("up", "-d", "--no-deps", "backend") -Action "Start ORCAS backend"
Wait-Http -Url "http://127.0.0.1:8000/healthz"

if ($IncludeMarketplace) {
    if (-not (Test-Path -LiteralPath (Join-Path $MarketplaceScraperPath "Dockerfile"))) {
        throw "Marketplace Scraper source was not found: $MarketplaceScraperPath"
    }
    $marketplaceEnvFile = Join-Path $MarketplaceScraperPath ".env"
    $marketplaceReady = Ensure-EnvFile -Path $marketplaceEnvFile -ExamplePath (Join-Path $MarketplaceScraperPath ".env.example") -Label "Marketplace Scraper"
    if (-not $marketplaceReady) {
        exit 2
    }
    $marketplaceEnv = Read-EnvFile $marketplaceEnvFile
    [void](Require-EnvValue $marketplaceEnv "API_KEY" 24)

    Write-Step "Building and starting optional Marketplace Scraper"
    if ($Rebuild -or -not (Test-ImageExists $MarketplaceImage)) {
        Invoke-Docker -Arguments @("build", "-t", $MarketplaceImage, $MarketplaceScraperPath) -Action "Build Marketplace Scraper"
    }
    Remove-ContainerForRebuild "marketplace-scraper-api"
    if (-not (Test-ContainerExists "marketplace-scraper-api")) {
        Invoke-Docker -Arguments @(
            "run", "-d",
            "--name", "marketplace-scraper-api",
            "--restart", "unless-stopped",
            "--env-file", $marketplaceEnvFile,
            "-e", "PORT=3000",
            "-e", "SCRAPER_DATA_DIR=/data",
            "-p", "127.0.0.1:3101:3000",
            "--mount", "type=volume,source=marketplace-scraper-data,target=/data",
            $MarketplaceImage
        ) -Action "Create Marketplace Scraper container"
    } elseif (-not (Test-ContainerRunning "marketplace-scraper-api")) {
        Invoke-Docker -Arguments @("start", "marketplace-scraper-api") -Action "Start Marketplace Scraper"
    }
    Wait-Http -Url "http://127.0.0.1:3101/healthz"
}

if ($FrontendMode -eq "SelfHost") {
    if (-not $PublicApiUrl) {
        $PublicApiUrl = [string]$orcasEnv["CLOUDFLARE_PUBLIC_URL"]
    }
    if (-not $PublicApiUrl -or $PublicApiUrl -notmatch "^https?://") {
        throw "SelfHost frontend requires -PublicApiUrl https://api.your-domain.com."
    }

    Write-Step "Building and starting self-hosted frontend"
    Invoke-Docker -Arguments @(
        "run", "--rm",
        "--mount", "type=bind,source=$([IO.Path]::GetFullPath($FrontendDir)),target=/app",
        "-w", "/app",
        "node:24-bookworm-slim",
        "npm", "ci"
    ) -Action "Install frontend dependencies"
    Invoke-Docker -Arguments @(
        "run", "--rm",
        "-e", "VITE_API_BASE=$($PublicApiUrl.TrimEnd('/'))",
        "--mount", "type=bind,source=$([IO.Path]::GetFullPath($FrontendDir)),target=/app",
        "-w", "/app",
        "node:24-bookworm-slim",
        "npm", "run", "build"
    ) -Action "Build frontend"

    Remove-ContainerForRebuild "orcas-frontend"
    if (-not (Test-ContainerExists "orcas-frontend")) {
        Invoke-Docker -Arguments @(
            "run", "-d",
            "--name", "orcas-frontend",
            "--restart", "unless-stopped",
            "-p", "$($FrontendBindAddress):$($FrontendPort):80",
            "--mount", "type=bind,source=$([IO.Path]::GetFullPath((Join-Path $FrontendDir 'dist'))),target=/usr/share/nginx/html,readonly",
            "nginx:alpine"
        ) -Action "Create frontend container"
    } elseif (-not (Test-ContainerRunning "orcas-frontend")) {
        Invoke-Docker -Arguments @("start", "orcas-frontend") -Action "Start frontend"
    }
    Wait-Http -Url "http://127.0.0.1:$FrontendPort"
}

if ($RegisterAutomation) {
    Write-Step "Registering Windows backup and recovery tasks"
    & (Join-Path $PSScriptRoot "register-database-backup.ps1")
    if ($FrontendMode -eq "Vercel") {
        & (Join-Path $PSScriptRoot "register-production-auto-start.ps1")
        & (Join-Path $PSScriptRoot "register-production-watchdog.ps1")
    } else {
        Write-Warning "Auto-start/watchdog registration was skipped because the existing watchdog targets the Vercel production frontend."
    }
}

Show-Status
Write-Host ""
Write-Host "Self-host setup completed." -ForegroundColor Green
Write-Host "Next: configure a named Cloudflare Tunnel, verify CORS, test login, then run a fresh database backup."
