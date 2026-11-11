param([string]$Config='configs/ladder-20261029.json')
$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$settings=Get-Content -LiteralPath (Join-Path $projectRoot $Config) -Raw | ConvertFrom-Json
$runRoot=Join-Path $projectRoot $settings.run_directory
New-Item -ItemType Directory -Force -Path $runRoot | Out-Null
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
$runner=Start-Process -FilePath $pythonExe -ArgumentList @('-m','vgc_pipeline.ladder_schedule5','run','--config',('"'+$Config+'"')) -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'controller-output.log') -RedirectStandardError (Join-Path $runRoot 'controller-error.log') -PassThru
$runner.WaitForExit()
exit $runner.ExitCode
