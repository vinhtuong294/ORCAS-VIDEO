param(
    [Parameter(Mandatory = $true)]
    [string]$Archive,

    [Parameter(Mandatory = $true)]
    [string]$Destination
)

$ErrorActionPreference = "Stop"

$ArchivePath = (Resolve-Path -LiteralPath $Archive).Path
$DestinationPath = [System.IO.Path]::GetFullPath($Destination)
$OpenSsl = Get-Command openssl -ErrorAction SilentlyContinue

if (-not $OpenSsl) {
    $BundledOpenSsl = "C:\Program Files\Git\usr\bin\openssl.exe"
    if (Test-Path -LiteralPath $BundledOpenSsl) {
        $OpenSsl = Get-Item -LiteralPath $BundledOpenSsl
    } else {
        throw "OpenSSL was not found. Install Git for Windows or OpenSSL first."
    }
}

New-Item -ItemType Directory -Force -Path $DestinationPath | Out-Null
$TemporaryRoot = Join-Path ([System.IO.Path]::GetTempPath()) "orcas-video-restore"
New-Item -ItemType Directory -Force -Path $TemporaryRoot | Out-Null
$TemporaryArchive = Join-Path $TemporaryRoot "orcas-sensitive-data-20260723.tar.gz"

try {
    & $OpenSsl.Source enc -d -aes-256-cbc -pbkdf2 -iter 600000 `
        -in $ArchivePath -out $TemporaryArchive
    if ($LASTEXITCODE -ne 0) {
        throw "OpenSSL could not decrypt the backup. Check the password."
    }

    tar -xzf $TemporaryArchive -C $DestinationPath
    if ($LASTEXITCODE -ne 0) {
        throw "The decrypted archive could not be extracted."
    }

    Write-Host "Backup restored to: $DestinationPath"
} finally {
    if (Test-Path -LiteralPath $TemporaryArchive) {
        Remove-Item -LiteralPath $TemporaryArchive -Force
    }
}
