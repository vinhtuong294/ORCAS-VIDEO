param(
    [string]$TaskName = "OrcasVideoAutoStart",
    [int]$DelaySeconds = 45
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $PSScriptRoot "start-production-stack.ps1"
$TaskLogPath = Join-Path $Root ".runtime\auto-start-task.log"

if (-not (Test-Path $ScriptPath)) {
    throw "Production auto-start script not found: $ScriptPath"
}

$taskCommand = @(
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$ScriptPath`""
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskCommand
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
    -Description "Recover ORCAS production after Windows login: Docker, backend, Cloudflare tunnel, and Vercel API sync." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $TaskLogPath) | Out-Null
Set-Content `
    -Path $TaskLogPath `
    -Value "Registered $TaskName at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') for $env:USERNAME using $ScriptPath"

Write-Host "Registered scheduled task: $TaskName"
Write-Host "It will run $DelaySeconds seconds after Windows login."
Write-Host "Script: $ScriptPath"
