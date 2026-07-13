param(
    [string]$Domain = "",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\ngrok-path.ps1"
$Root = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $Root ".runtime"
$OutPath = Join-Path $RuntimeDir "ngrok.log"
$ErrPath = Join-Path $RuntimeDir "ngrok.err.log"

$NgrokPath = Get-NgrokPath
if (-not $NgrokPath) {
    throw "ngrok CLI is not installed. Install it from https://ngrok.com/download or with winget/choco first."
}

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

Push-Location $Root
try {
    docker compose up -d backend | Out-Host
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/healthz" -TimeoutSec 15
    if ($health.status -ne "ok") {
        throw "Backend health check did not return ok."
    }
} finally {
    Pop-Location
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

$existing = Get-CimInstance Win32_Process -Filter "name='ngrok.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "* http *$Port*" }

if ($existing) {
    Write-Host "An ngrok HTTP tunnel for port $Port is already running:"
    $existing | Select-Object ProcessId, CommandLine | Format-Table | Out-Host
} else {
    Remove-Item -Force -ErrorAction SilentlyContinue $OutPath, $ErrPath

    $args = @("http", "$Port", "--log=stdout", "--log-format=logfmt")
    if ($Domain) {
        $domainUrl = $Domain.Trim()
        if ($domainUrl -notmatch "^https?://") {
            $domainUrl = "https://$domainUrl"
        }
        $args += "--url=$domainUrl"
    }

    $process = Start-Process -FilePath $NgrokPath `
        -ArgumentList $args `
        -WorkingDirectory $Root `
        -RedirectStandardOutput $OutPath `
        -RedirectStandardError $ErrPath `
        -WindowStyle Hidden `
        -PassThru
}

Write-Host "Waiting for ngrok URL..."
for ($i = 1; $i -le 30; $i++) {
    $url = Get-NgrokPublicUrl
    if ($url) {
        Write-Host "ngrok URL: $url"
        Write-Host "Health check: $url/healthz"
        exit 0
    }

    if ($process -and $process.HasExited) {
        break
    }

    Start-Sleep -Seconds 1
}

Write-Host "ngrok did not produce a public URL."
Write-Host "Check logs:"
Write-Host "  $OutPath"
Write-Host "  $ErrPath"
if (Test-Path $ErrPath) {
    Write-Host ""
    Get-Content $ErrPath -Tail 20 | Out-Host
}
exit 1
