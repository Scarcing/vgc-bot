$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$runRoot=Join-Path $projectRoot 'artifacts\stage5-20261030'
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $projectRoot
try {
    # A one-shot Windows task owns this waiting wrapper, independently of the app.
    $runner=Start-Process -FilePath $pythonExe -ArgumentList @('-u','-m','vgc_pipeline.stage5_supervisor','--config','configs/stage5-20261030.json') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'supervisor-console.log') -RedirectStandardError (Join-Path $runRoot 'supervisor-error.log') -PassThru
    $runner.WaitForExit()
    exit $runner.ExitCode
} finally { Pop-Location }
