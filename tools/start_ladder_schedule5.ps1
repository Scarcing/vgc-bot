$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$runRoot=Join-Path $projectRoot 'artifacts\ladder-20261029-overnight'
New-Item -ItemType Directory -Force -Path $runRoot | Out-Null
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
$runner=Start-Process -FilePath $pythonExe -ArgumentList @('-m','vgc_pipeline.ladder_schedule5','run','--config','configs/ladder-20261029.json') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'controller-output.log') -RedirectStandardError (Join-Path $runRoot 'controller-error.log') -PassThru
$runner.WaitForExit()
exit $runner.ExitCode
