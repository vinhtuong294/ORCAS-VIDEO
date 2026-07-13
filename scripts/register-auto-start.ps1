param(
    [string]$Domain = "https://coexist-smuggling-cattle.ngrok-free.dev",
    [string]$TaskName = "OrcasVideoAutoStart"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $PSScriptRoot "start-public-stack.ps1"
$TaskLogPath = Join-Path $Root ".runtime\auto-start-task.log"

if (-not (Test-Path $ScriptPath)) {
    throw "Auto-start script not found: $ScriptPath"
}

$taskCommand = @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$ScriptPath`"",
    "-Domain", "`"$Domain`""
) -join " "

$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskCommand
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = "PT30S"
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 2)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Start ORCAS Docker backend, PostgreSQL, and ngrok tunnel after Windows login." `
    -Force | Out-Null

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $TaskLogPath) | Out-Null
Set-Content -Path $TaskLogPath -Value "Registered $TaskName at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') for $env:USERNAME"

Write-Host "Registered scheduled task: $TaskName"
Write-Host "It will run 30 seconds after Windows login."
Write-Host "Domain: $Domain"
