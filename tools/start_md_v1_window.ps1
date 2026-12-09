param([ValidateSet('cts','ots')][string]$Mode='cts')
$ErrorActionPreference='Stop'
$taskRoot=Split-Path -Parent $PSScriptRoot
$pythonExe=Join-Path $taskRoot '.venv\Scripts\python.exe'
$profilePath='configs/md-v1-'+$Mode+'.json'
$profile=Get-Content -LiteralPath (Join-Path $taskRoot $profilePath) -Raw | ConvertFrom-Json
$runRoot=[IO.Path]::GetFullPath((Join-Path $taskRoot $profile.run_directory))
if (!$runRoot.StartsWith($taskRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Run directory must stay inside the project.' }
Push-Location -LiteralPath $taskRoot
try {
    $runner=Start-Process -FilePath $pythonExe -ArgumentList @('-u','-m','vgc_pipeline.md_v1_supervisor','--config',$profilePath) -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'supervisor-console.log') -RedirectStandardError (Join-Path $runRoot 'supervisor-error.log') -PassThru
    $runner.WaitForExit()
    exit $runner.ExitCode
} finally { Pop-Location }
