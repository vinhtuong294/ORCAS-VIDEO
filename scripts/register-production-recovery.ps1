param(
    [string]$TaskName = "OrcasVideoAutoStart",
    [int]$DelaySeconds = 45
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$RecoveryScript = Join-Path $PSScriptRoot "recover-production-after-login.ps1"
$RegistrationLog = Join-Path $Root ".runtime\auto-start-task.log"

if (-not (Test-Path $RecoveryScript)) {
    throw "Recovery script not found: $RecoveryScript"
}

$arguments = @(
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$RecoveryScript`""
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arguments
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = "PT${DelaySeconds}S"
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20) `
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
    -Description "Recover ORCAS production after login: Docker, backend, Cloudflare tunnel, and Vercel API sync." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $RegistrationLog) | Out-Null
Set-Content `
    -Path $RegistrationLog `
    -Value "Registered $TaskName at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') using $RecoveryScript"

Write-Host "Registered scheduled task: $TaskName"
Write-Host "Runs $DelaySeconds seconds after login."
Write-Host "Recovery script: $RecoveryScript"
