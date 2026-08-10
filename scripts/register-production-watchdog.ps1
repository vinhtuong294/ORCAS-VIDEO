param(
    [string]$TaskName = "OrcasVideoWatchdog",
    [int]$IntervalMinutes = 60
)

$ErrorActionPreference = "Stop"

if ($IntervalMinutes -lt 60) {
    throw "IntervalMinutes must be at least 60 to prevent continuous recovery attempts."
}

$Root = Split-Path -Parent $PSScriptRoot
$WatchdogScript = Join-Path $PSScriptRoot "watch-production.ps1"
$RegistrationLog = Join-Path $Root ".runtime\watchdog-task.log"

if (-not (Test-Path -LiteralPath $WatchdogScript)) {
    throw "Watchdog script not found: $WatchdogScript"
}

$arguments = @(
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$WatchdogScript`""
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes($IntervalMinutes) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew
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
    -Description "Check ORCAS production every $IntervalMinutes minutes and recover Docker, backend, tunnel, CORS, and Vercel routing when needed." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $RegistrationLog) | Out-Null
Set-Content `
    -LiteralPath $RegistrationLog `
    -Value "Registered $TaskName at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') using $WatchdogScript"

Write-Host "Registered scheduled task: $TaskName"
Write-Host "Runs every $IntervalMinutes minutes while the Windows user session is active."
Write-Host "Watchdog script: $WatchdogScript"
