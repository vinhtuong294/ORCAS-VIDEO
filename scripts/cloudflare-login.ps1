$ErrorActionPreference = "Stop"

Write-Host "A browser window will open for Cloudflare login."
Write-Host "After login, choose the domain you want to use for this backend."
cloudflared tunnel login
