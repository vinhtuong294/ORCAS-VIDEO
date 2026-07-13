param(
    [string]$TunnelName = "orcas-backend",
    [Parameter(Mandatory = $true)]
    [string]$Hostname,
    [string]$ServiceUrl = "http://localhost:8000"
)

$ErrorActionPreference = "Stop"
$CloudflaredDir = Join-Path $HOME ".cloudflared"
$ConfigPath = Join-Path $CloudflaredDir "orcas-backend-config.yml"

New-Item -ItemType Directory -Force -Path $CloudflaredDir | Out-Null

Write-Host "Checking tunnel: $TunnelName"
$existingJson = cloudflared tunnel list --output json
if ($LASTEXITCODE -ne 0) {
    throw "Cloudflare is not authenticated yet. Run .\scripts\cloudflare-login.ps1 first."
}

$tunnel = ($existingJson | ConvertFrom-Json) | Where-Object { $_.name -eq $TunnelName } | Select-Object -First 1

if (-not $tunnel) {
    Write-Host "Creating tunnel: $TunnelName"
    cloudflared tunnel create $TunnelName | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create tunnel '$TunnelName'."
    }

    $tunnelsJson = cloudflared tunnel list --output json
    if ($LASTEXITCODE -ne 0) {
        throw "Could not list tunnels after creating '$TunnelName'."
    }

    $tunnel = ($tunnelsJson | ConvertFrom-Json) | Where-Object { $_.name -eq $TunnelName } | Select-Object -First 1
    if (-not $tunnel) {
        throw "Could not find tunnel '$TunnelName' after creation."
    }
}

$TunnelId = $tunnel.id
$CredentialsPath = Join-Path $CloudflaredDir "$TunnelId.json"

$config = @"
tunnel: $TunnelId
credentials-file: $CredentialsPath

ingress:
  - hostname: $Hostname
    service: $ServiceUrl
  - service: http_status:404
"@

Set-Content -Path $ConfigPath -Value $config -Encoding utf8

Write-Host "Routing DNS: $Hostname -> $TunnelName"
cloudflared tunnel route dns $TunnelName $Hostname | Out-Host
if ($LASTEXITCODE -ne 0) {
    throw "Could not route DNS for '$Hostname'. Check that the domain is active in Cloudflare."
}

Write-Host "Config created: $ConfigPath"
Write-Host "Run tunnel with:"
Write-Host "  cloudflared tunnel --config `"$ConfigPath`" run"
Write-Host "Install as Windows service from an Administrator terminal after testing:"
Write-Host "  cloudflared service install"
