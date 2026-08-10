param(
    [string]$TaskName = "OrcasVideoDatabaseBackup",
    [string]$DailyAt = "03:15"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$BackupScript = Join-Path $PSScriptRoot "backup-prod.ps1"
$RegistrationLog = Join-Path $Root ".runtime\database-backup-task.log"

if (-not (Test-Path -LiteralPath $BackupScript)) {
    throw "Database backup script not found: $BackupScript"
}

try {
    $runAt = [DateTime]::ParseExact($DailyAt, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
} catch {
    throw "DailyAt must use the 24-hour HH:mm format."
}

$arguments = @(
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$BackupScript`""
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments
$trigger = New-ScheduledTaskTrigger -Daily -At $runAt
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Create a validated ORCAS PostgreSQL dump every day and remove expired dump files from the dedicated backup directory." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $RegistrationLog) | Out-Null
Set-Content `
    -LiteralPath $RegistrationLog `
    -Value "Registered $TaskName at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') using $BackupScript"

Write-Host "Registered scheduled task: $TaskName"
Write-Host "Runs daily at $DailyAt while the Windows user session is active."
Write-Host "Backup script: $BackupScript"
