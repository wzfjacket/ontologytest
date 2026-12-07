$ErrorActionPreference = 'Stop'
$wineApp = $PSScriptRoot
$wineUrl = 'http://127.0.0.1:8766'
try {
    $wineStatus = Invoke-RestMethod -Uri "$wineUrl/api/status" -TimeoutSec 3
    if ($wineStatus.url -eq $wineUrl) { Start-Process $wineUrl; exit 0 }
} catch {}
$winePython = Join-Path $wineApp '.venv\Scripts\python.exe'
$wineLauncher = Join-Path $wineApp 'launch.py'
$wineState = Join-Path $wineApp 'state'
New-Item -ItemType Directory -Path $wineState -Force | Out-Null
Start-Process -FilePath $winePython -ArgumentList @('"' + $wineLauncher + '"') -WorkingDirectory $wineApp -WindowStyle Hidden -RedirectStandardOutput (Join-Path $wineState 'server.stdout.log') -RedirectStandardError (Join-Path $wineState 'server.stderr.log') | Out-Null
for ($wineTry=0; $wineTry -lt 30; $wineTry++) {
    Start-Sleep -Seconds 1
    try { $wineStatus = Invoke-RestMethod -Uri "$wineUrl/api/status" -TimeoutSec 2; if ($wineStatus.url -eq $wineUrl) { Start-Process $wineUrl; exit 0 } } catch {}
}
Write-Error '服务未能启动，请查看 state\server.stderr.log。'
