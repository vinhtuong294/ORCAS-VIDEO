Add-Type @"
using System;
using System.Runtime.InteropServices;

public static class MonitorPower
{
    [DllImport("user32.dll", CharSet = CharSet.Auto)]
    public static extern IntPtr SendMessage(
        IntPtr hWnd,
        uint Msg,
        IntPtr wParam,
        IntPtr lParam
    );
}
"@

Start-Sleep -Milliseconds 400

$broadcastHandle = [IntPtr]0xffff
$systemCommand = 0x0112
$monitorPowerCommand = [IntPtr]0xF170
$turnMonitorOff = [IntPtr]2

[void][MonitorPower]::SendMessage(
    $broadcastHandle,
    $systemCommand,
    $monitorPowerCommand,
    $turnMonitorOff
)
