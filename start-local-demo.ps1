$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$frontend = Join-Path $root 'frontend'
$vite = Join-Path $frontend 'node_modules\vite\bin\vite.js'
if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $vite)) {
    throw 'Install the dependencies first (see LOCAL_DEMO.md).'
}
foreach ($port in 8086, 5176) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
        throw "Port $port is already in use. Check http://127.0.0.1:5176/ or close the process using the port."
    }
}

$oldDemo = $env:AMA_LOCAL_DEMO
$oldWeb = $env:VITE_LOCAL_DEMO
$oldApi = $env:AMA_DEV_API
try {
    $env:AMA_LOCAL_DEMO = '1'
    $env:VITE_LOCAL_DEMO = '1'
    $env:AMA_DEV_API = 'http://127.0.0.1:8086'
    $backend = Start-Process -FilePath $python -ArgumentList '-m uvicorn app.main:app --host 127.0.0.1 --port 8086' `
        -WorkingDirectory (Join-Path $root 'backend') -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $root 'backend.local-demo.log') `
        -RedirectStandardError (Join-Path $root 'backend.err.local-demo.log')
    $web = Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList 'node_modules/vite/bin/vite.js --port 5176 --strictPort' `
        -WorkingDirectory $frontend -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $root 'frontend.local-demo.log') `
        -RedirectStandardError (Join-Path $root 'frontend.err.local-demo.log')
    for ($i = 0; $i -lt 15; $i++) {
        if ($web.HasExited -or $backend.HasExited) {
            throw 'A service exited. Check the *.local-demo.log files.'
        }
        try {
            $response = Invoke-WebRequest 'http://127.0.0.1:5176/api/v1/local-demo/floor-plan.png' -UseBasicParsing -TimeoutSec 1
            if ($response.Headers['Content-Type'] -like 'image/png*') {
                Write-Output "Open http://127.0.0.1:5176/ - backend PID $($backend.Id), frontend PID $($web.Id)"
                return
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    throw 'Local demo did not become ready. Check the *.local-demo.log files.'
} finally {
    $env:AMA_LOCAL_DEMO = $oldDemo
    $env:VITE_LOCAL_DEMO = $oldWeb
    $env:AMA_DEV_API = $oldApi
}
