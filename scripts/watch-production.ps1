param(
    [int]$Port = 8000,
    [int]$BackendRecoveryTimeoutSeconds = 120,
    [string]$ProductionUrl = "https://orcas-video.vercel.app"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "production-watchdog.log"
$RecoveryScript = Join-Path $PSScriptRoot "recover-production-after-login.ps1"
$TunnelContainer = "orcas-cloudflare-tunnel"

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

function Write-WatchdogLog {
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

function Test-DockerReady {
    try {
        & $DockerCli info *> $null
        return $LASTEXITCODE -eq 0
    } catch {
        return $false
    }
}

function Test-ContainerRunning {
    param([string]$Name)

    try {
        $running = & $DockerCli inspect --format "{{.State.Running}}" $Name 2> $null
        return $LASTEXITCODE -eq 0 -and $running -eq "true"
    } catch {
        return $false
    }
}

function Test-Http {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 10
    )

    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSeconds
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Wait-Http {
    param(
        [string]$Url,
        [int]$TimeoutSeconds
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Http -Url $Url -TimeoutSeconds 8) {
            return $true
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Get-ProductionApiUrl {
    $savedPath = Join-Path $RuntimeDir "vercel-api-url.txt"
    $savedUrl = ""
    if (Test-Path -LiteralPath $savedPath) {
        $savedUrl = (Get-Content -LiteralPath $savedPath -Raw).Trim().TrimEnd("/")
    }

    try {
        $stamp = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        $html = (Invoke-WebRequest `
            -Uri "$ProductionUrl/?watchdog_check=$stamp" `
            -UseBasicParsing `
            -TimeoutSec 20).Content
        $assetPath = [regex]::Match($html, 'src="([^"]+\.js)"').Groups[1].Value
        if ($assetPath) {
            $assetUrl = if ($assetPath -match "^https?://") {
                $assetPath
            } else {
                "$($ProductionUrl.TrimEnd('/'))$assetPath"
            }
            $bundle = (Invoke-WebRequest -Uri $assetUrl -UseBasicParsing -TimeoutSec 40).Content
            if ($savedUrl -and $bundle.Contains($savedUrl)) {
                return $savedUrl
            }

            $matches = [regex]::Matches(
                $bundle,
                'https://[-a-z0-9.]+(?:trycloudflare\.com|ngrok-free\.dev)',
                [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
            )
            if ($matches.Count -gt 0) {
                return $matches[$matches.Count - 1].Value.TrimEnd("/")
            }
        }
    } catch {
        Write-WatchdogLog "Could not inspect the production bundle: $($_.Exception.Message)"
    }

    if ($savedUrl) {
        return $savedUrl
    }
    return ""
}

$script:RecoveryAttempted = $false

function Invoke-Recovery {
    if ($script:RecoveryAttempted) {
        throw "Full production recovery was already attempted during this hourly watchdog cycle."
    }
    $script:RecoveryAttempted = $true

    if (-not (Test-Path -LiteralPath $RecoveryScript)) {
        throw "Recovery script was not found: $RecoveryScript"
    }

    Write-WatchdogLog "Invoking full production recovery."
    & powershell.exe `
        -NoProfile `
        -NonInteractive `
        -ExecutionPolicy Bypass `
        -File $RecoveryScript `
        -Port $Port `
        -ProductionUrl $ProductionUrl
    if ($LASTEXITCODE -ne 0) {
        throw "Full production recovery failed with exit code $LASTEXITCODE."
    }
}

$mutex = New-Object System.Threading.Mutex($false, "Global\OrcasVideoWatchdog")
$ownsMutex = $false
try {
    try {
        $ownsMutex = $mutex.WaitOne(0)
    } catch [System.Threading.AbandonedMutexException] {
        $ownsMutex = $true
    }

    if (-not $ownsMutex) {
        Write-WatchdogLog "Another watchdog instance is still running; skipping this cycle."
        exit 0
    }

    $DockerCli = Resolve-DockerCli
    Write-WatchdogLog "Starting production health check."

    $lastBoot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
    if ($lastBoot -and (Get-Date) -lt $lastBoot.AddSeconds(120)) {
        Write-WatchdogLog "Windows boot grace period is active; auto-start recovery will handle startup."
        exit 0
    }

    $autoStartTask = Get-ScheduledTask -TaskName "OrcasVideoAutoStart" -ErrorAction SilentlyContinue
    if ($autoStartTask -and $autoStartTask.State -eq "Running") {
        Write-WatchdogLog "Auto-start recovery is already running; skipping this cycle."
        exit 0
    }

    if (-not (Test-DockerReady)) {
        Write-WatchdogLog "Docker is unavailable."
        Invoke-Recovery
    }

    $missingOrStopped = @(
        "orcas-postgres",
        "orcas-backend",
        $TunnelContainer
    ) | Where-Object { -not (Test-ContainerRunning $_) }

    if ($missingOrStopped.Count -gt 0) {
        Write-WatchdogLog "Required containers need recovery: $($missingOrStopped -join ', ')."
        Invoke-Recovery
    }

    $localHealthUrl = "http://127.0.0.1:$Port/healthz"
    if (-not (Test-Http -Url $localHealthUrl)) {
        Write-WatchdogLog "Local backend is unhealthy; restarting the backend container."
        & $DockerCli restart "orcas-backend" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Could not restart the backend container."
        }

        if (-not (Wait-Http -Url $localHealthUrl -TimeoutSeconds $BackendRecoveryTimeoutSeconds)) {
            Write-WatchdogLog "Backend restart was insufficient; recreating it from Compose."
            Push-Location $Root
            try {
                & $DockerCli compose up -d --no-deps --force-recreate backend | Out-Host
                if ($LASTEXITCODE -ne 0) {
                    throw "Could not recreate the backend container."
                }
            } finally {
                Pop-Location
            }

            if (-not (Wait-Http -Url $localHealthUrl -TimeoutSeconds $BackendRecoveryTimeoutSeconds)) {
                throw "Local backend is still unhealthy after recreation."
            }
        }
    }

    $publicUrl = Get-ProductionApiUrl
    if (-not $publicUrl) {
        Write-WatchdogLog "The production API URL could not be determined."
        Invoke-Recovery
        $publicUrl = Get-ProductionApiUrl
    }

    if (-not $publicUrl) {
        throw "The production API URL is still unavailable after recovery."
    }

    if (-not (Test-Http -Url "$publicUrl/healthz" -TimeoutSeconds 15)) {
        if ($publicUrl -match '\.trycloudflare\.com$') {
            Write-WatchdogLog "Quick Tunnel is unhealthy; replacing its ephemeral container."
            & $DockerCli rm -f $TunnelContainer | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Could not replace the Cloudflare Quick Tunnel container."
            }
            Invoke-Recovery
        } else {
            Write-WatchdogLog "Stable tunnel is unhealthy; restarting its container."
            & $DockerCli restart $TunnelContainer | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Could not restart the stable tunnel container."
            }
            if (-not (Wait-Http -Url "$publicUrl/healthz" -TimeoutSeconds 120)) {
                throw "Stable public backend is still unhealthy after tunnel restart."
            }
        }
    }

    if (-not (Test-Http -Url $ProductionUrl -TimeoutSeconds 20)) {
        throw "Production frontend is unavailable at $ProductionUrl."
    }

    $effectivePublicUrl = Get-ProductionApiUrl
    if (-not $effectivePublicUrl) {
        throw "Could not determine the effective public API URL."
    }
    if (-not (Test-Http -Url "$effectivePublicUrl/healthz" -TimeoutSeconds 15)) {
        throw "Public backend is unavailable at $effectivePublicUrl."
    }
    Set-Content -LiteralPath (Join-Path $RuntimeDir "public-backend-url.txt") -Value $effectivePublicUrl
    Set-Content -LiteralPath (Join-Path $RuntimeDir "vercel-api-url.txt") -Value $effectivePublicUrl

    $preflight = Invoke-WebRequest `
        -Uri "$effectivePublicUrl/auth/login" `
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

    Write-WatchdogLog "Production is healthy: frontend, backend, tunnel, and CORS."
    exit 0
} catch {
    Write-WatchdogLog "ERROR: $($_.Exception.Message)"
    exit 1
} finally {
    if ($ownsMutex) {
        $mutex.ReleaseMutex()
    }
    $mutex.Dispose()
}
