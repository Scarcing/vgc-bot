$ErrorActionPreference='Stop'
$taskRoot=Split-Path -Parent $PSScriptRoot
$pythonExe=Join-Path $taskRoot '.venv\Scripts\python.exe'
$runRoot=Join-Path $taskRoot 'artifacts\stage6-20261120'
Push-Location -LiteralPath $taskRoot
try {
    # Windows Task Scheduler owns this wrapper, independently of the Codex app.
    # Persisted user pause/stop and the absolute deadline are never overwritten.
    $runner=Start-Process -FilePath $pythonExe -ArgumentList @('-u','-m','vgc_pipeline.stage6_supervisor','--config','configs/stage6-20261120.json') -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'supervisor-console.log') -RedirectStandardError (Join-Path $runRoot 'supervisor-error.log') -PassThru
    $runner.WaitForExit()
    exit $runner.ExitCode
} finally { Pop-Location }
