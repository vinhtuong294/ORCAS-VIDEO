$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$RootEnvPath = Join-Path $Root ".env"
$BackendEnvPath = Join-Path $Root "backend\.env"
$KeysToSync = @("GEMINI_API_KEY", "GEMINI_MODEL")

if (-not (Test-Path $BackendEnvPath)) {
    throw "Missing backend env file: $BackendEnvPath"
}
if (-not (Test-Path $RootEnvPath)) {
    throw "Missing root env file: $RootEnvPath"
}

$backendValues = @{}
foreach ($line in Get-Content $BackendEnvPath) {
    foreach ($key in $KeysToSync) {
        if ($line -match "^$([regex]::Escape($key))=") {
            $backendValues[$key] = $line -replace "^$([regex]::Escape($key))=", ""
        }
    }
}

$rootLines = [System.Collections.Generic.List[string]]::new()
foreach ($line in Get-Content $RootEnvPath) {
    $matchedKey = $null
    foreach ($key in $KeysToSync) {
        if ($line -match "^$([regex]::Escape($key))=") {
            $matchedKey = $key
            break
        }
    }

    if ($matchedKey -and $backendValues.ContainsKey($matchedKey)) {
        $rootLines.Add("$matchedKey=$($backendValues[$matchedKey])")
    } else {
        $rootLines.Add($line)
    }
}

foreach ($key in $KeysToSync) {
    if (-not ($rootLines | Where-Object { $_ -match "^$([regex]::Escape($key))=" }) -and $backendValues.ContainsKey($key)) {
        $rootLines.Add("$key=$($backendValues[$key])")
    }
}

Set-Content -Path $RootEnvPath -Value $rootLines -Encoding utf8

foreach ($key in $KeysToSync) {
    $value = if ($backendValues.ContainsKey($key)) { $backendValues[$key] } else { "" }
    Write-Host "$key synced: $([bool]$value.Trim()) length: $($value.Trim().Length)"
}
