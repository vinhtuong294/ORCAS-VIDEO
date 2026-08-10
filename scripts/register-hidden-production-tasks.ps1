param(
    [int]$AutoStartDelaySeconds = 45,
    [int]$WatchdogIntervalMinutes = 60,
    [string]$BackupDailyAt = "03:15"
)

$ErrorActionPreference = "Stop"

if ($AutoStartDelaySeconds -lt 0) {
    throw "AutoStartDelaySeconds must be zero or greater."
}
if ($WatchdogIntervalMinutes -lt 60) {
    throw "WatchdogIntervalMinutes must be at least 60 to prevent continuous recovery attempts."
}

$Root = Split-Path -Parent $PSScriptRoot
$RecoveryScript = Join-Path $PSScriptRoot "recover-production-after-login.ps1"
$WatchdogScript = Join-Path $PSScriptRoot "watch-production.ps1"
$BackupScript = Join-Path $PSScriptRoot "backup-prod.ps1"
$RegistrationLog = Join-Path $Root ".runtime\hidden-production-tasks.log"

foreach ($scriptPath in @($RecoveryScript, $WatchdogScript, $BackupScript)) {
    if (-not (Test-Path -LiteralPath $scriptPath)) {
        throw "Required script was not found: $scriptPath"
    }
}

try {
    $backupTime = [DateTime]::ParseExact(
        $BackupDailyAt,
        "HH:mm",
        [Globalization.CultureInfo]::InvariantCulture
    )
} catch {
    throw "BackupDailyAt must use the 24-hour HH:mm format."
}

function New-HiddenPowerShellAction {
    param([string]$ScriptPath)

    $arguments = @(
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle", "Hidden",
        "-ExecutionPolicy", "Bypass",
        "-File", "`"$ScriptPath`""
    ) -join " "

    return New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments
}

$principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Limited

$autoStartTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$autoStartTrigger.Delay = "PT${AutoStartDelaySeconds}S"
$autoStartSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -Hidden `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName "OrcasVideoAutoStart" `
    -Action (New-HiddenPowerShellAction -ScriptPath $RecoveryScript) `
    -Trigger $autoStartTrigger `
    -Settings $autoStartSettings `
    -Principal $principal `
    -Description "Silently recover ORCAS production after Windows login." `
    -Force | Out-Null

$watchdogTrigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes($WatchdogIntervalMinutes) `
    -RepetitionInterval (New-TimeSpan -Minutes $WatchdogIntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$watchdogSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -Hidden `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName "OrcasVideoWatchdog" `
    -Action (New-HiddenPowerShellAction -ScriptPath $WatchdogScript) `
    -Trigger $watchdogTrigger `
    -Settings $watchdogSettings `
    -Principal $principal `
    -Description "Silently check ORCAS production every $WatchdogIntervalMinutes minutes and recover it when needed." `
    -Force | Out-Null

$backupTrigger = New-ScheduledTaskTrigger -Daily -At $backupTime
$backupSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -Hidden `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5)

Register-ScheduledTask `
    -TaskName "OrcasVideoDatabaseBackup" `
    -Action (New-HiddenPowerShellAction -ScriptPath $BackupScript) `
    -Trigger $backupTrigger `
    -Settings $backupSettings `
    -Principal $principal `
    -Description "Silently create the daily ORCAS PostgreSQL backup." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $RegistrationLog) | Out-Null
Set-Content `
    -LiteralPath $RegistrationLog `
    -Value "Registered hidden ORCAS tasks at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); watchdog interval: $WatchdogIntervalMinutes minutes."

Write-Host "Registered hidden ORCAS production tasks."
Write-Host "Auto-start delay: $AutoStartDelaySeconds seconds."
Write-Host "Watchdog interval: $WatchdogIntervalMinutes minutes."
Write-Host "Database backup time: $BackupDailyAt."
