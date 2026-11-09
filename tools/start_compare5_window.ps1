$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$runRoot=Join-Path $projectRoot 'artifacts\compare5-20261104'
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
$runner=Start-Process -FilePath $pythonExe -ArgumentList @('-u','-m','vgc_pipeline.compare5_supervisor','--config','configs/compare5-20261104.json') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'supervisor-console.log') -RedirectStandardError (Join-Path $runRoot 'supervisor-error.log') -PassThru
$runner.WaitForExit()
exit $runner.ExitCode
