param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("prod", "temp")]
    [string]$Target
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $Root ".env"
$Database = if ($Target -eq "prod") { "orcas_prod" } else { "orcas_temp" }

if (-not (Test-Path $EnvPath)) {
    throw "Missing .env at $EnvPath"
}

$content = Get-Content $EnvPath
$updated = $false
$content = $content | ForEach-Object {
    if ($_ -match "^POSTGRES_DB=") {
        $updated = $true
        "POSTGRES_DB=$Database"
    } else {
        $_
    }
}

if (-not $updated) {
    $content += "POSTGRES_DB=$Database"
}

Set-Content -Path $EnvPath -Value $content -Encoding utf8

Push-Location $Root
try {
    docker compose up -d --no-deps --force-recreate backend | Out-Host

    $health = $null
    for ($i = 1; $i -le 15; $i++) {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/healthz" -TimeoutSec 5
            break
        } catch {
            Start-Sleep -Seconds 1
        }
    }

    if (-not $health) {
        throw "Backend did not become healthy after switching to $Database"
    }

    Write-Host "Backend now uses: $Database"
    Write-Host "Backend health: $($health.status)"
} finally {
    Pop-Location
}
