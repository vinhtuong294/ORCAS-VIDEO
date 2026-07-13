param(
    [string]$ConfigPath = "$HOME\.cloudflared\orcas-backend-config.yml"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ConfigPath)) {
    throw "Missing Cloudflare config: $ConfigPath"
}

cloudflared tunnel --config $ConfigPath run
