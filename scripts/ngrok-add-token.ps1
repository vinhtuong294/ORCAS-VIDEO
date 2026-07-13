param(
    [string]$Token = "",
    [switch]$FromClipboard
)

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\ngrok-path.ps1"

$NgrokPath = Get-NgrokPath
if (-not $NgrokPath) {
    throw "ngrok CLI is not installed. Install it from https://ngrok.com/download or with winget/choco first."
}

if ($FromClipboard) {
    $Token = (Get-Clipboard -Raw).Trim()
}

if (-not $Token) {
    Write-Host "Tip: in classic Windows PowerShell, use right-click or Shift+Insert to paste. Ctrl+V may paste a control character."
    $Token = Read-Host "Paste ngrok authtoken"
}

$Token = $Token.Trim()
if ($Token -match "ngrok\s+config\s+add-authtoken\s+(.+)$") {
    $Token = $Matches[1].Trim()
}

if (-not $Token -or $Token.Length -lt 20 -or $Token -match "[\x00-\x1F\s]" -or $Token -match "^https?://") {
    throw "The ngrok authtoken does not look valid. Copy only the token value from https://dashboard.ngrok.com/get-started/your-authtoken."
}

& $NgrokPath config add-authtoken $Token | Out-Host
Write-Host "ngrok authtoken configured."
