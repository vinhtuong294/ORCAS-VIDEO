$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $PSScriptRoot "turn-off-screen.ps1"
$ShortcutPath = Join-Path ([Environment]::GetFolderPath("Desktop")) "Turn Off Screen.lnk"

if (-not (Test-Path $ScriptPath)) {
    throw "Missing script: $ScriptPath"
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($ShortcutPath)
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`""
$shortcut.WorkingDirectory = $Root
$shortcut.WindowStyle = 7
$shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,27"
$shortcut.Hotkey = "CTRL+ALT+O"
$shortcut.Description = "Turn off the monitor while keeping ORCAS running."
$shortcut.Save()

Write-Host "Created shortcut: $ShortcutPath"
Write-Host "Hotkey: Ctrl + Alt + O"
