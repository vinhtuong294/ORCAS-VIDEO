param(
    [string]$ServiceUrl = "http://localhost:8000"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $Root ".runtime"
$LogPath = Join-Path $RuntimeDir "cloudflared-quick.err.log"
$OutPath = Join-Path $RuntimeDir "cloudflared-quick.log"

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

$existing = Get-CimInstance Win32_Process -Filter "name='cloudflared.exe'" |
    Where-Object { $_.CommandLine -like "*tunnel --url $ServiceUrl*" }

if ($existing) {
    Write-Host "Quick tunnel is already running:"
    $existing | Select-Object ProcessId, CommandLine | Format-Table | Out-Host
} else {
    Start-Process -FilePath "cloudflared" `
        -ArgumentList @("tunnel", "--url", $ServiceUrl) `
        -WorkingDirectory $Root `
        -RedirectStandardOutput $OutPath `
        -RedirectStandardError $LogPath `
        -WindowStyle Hidden | Out-Null
}

Write-Host "Waiting for trycloudflare URL..."
for ($i = 1; $i -le 30; $i++) {
    if (Test-Path $LogPath) {
        $match = Select-String -Path $LogPath -Pattern "https://[-a-z0-9]+\.trycloudflare\.com" | Select-Object -Last 1
        if ($match) {
            $url = [regex]::Match($match.Line, "https://[-a-z0-9]+\.trycloudflare\.com").Value
            Write-Host "Quick tunnel URL: $url"
            Write-Host "Health check: $url/healthz"
            exit 0
        }
    }
    Start-Sleep -Seconds 1
}

throw "Could not find quick tunnel URL in $LogPath"
