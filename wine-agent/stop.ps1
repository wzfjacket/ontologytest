$ErrorActionPreference = 'Stop'
$winePidFile = Join-Path $PSScriptRoot 'state\server.pid'
if (!(Test-Path -LiteralPath $winePidFile)) { Write-Output '服务未运行。'; exit 0 }
$winePid = [int](Get-Content -LiteralPath $winePidFile)
$wineProc = Get-CimInstance Win32_Process -Filter "ProcessId = $winePid"
if ($wineProc -and $wineProc.CommandLine.Contains((Join-Path $PSScriptRoot 'launch.py'))) {
    Get-CimInstance Win32_Process -Filter "ParentProcessId = $winePid" | Where-Object { $_.Name -eq 'java.exe' -and $_.CommandLine.Contains('WineReasonerBridge') } | ForEach-Object { Stop-Process -Id $_.ProcessId }
    Stop-Process -Id $winePid
    Write-Output '葡萄酒智能体服务已停止。'
} else { Write-Output '记录的进程已退出，不执行其他进程操作。' }
