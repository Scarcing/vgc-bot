param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status',
      [string]$Until='', [string]$Config='configs/stage6-20261120.json')
$ErrorActionPreference='Stop'
$taskRoot=$PSScriptRoot
$pythonExe=Join-Path $taskRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $taskRoot
try {
    if ($Until -and $Action -ne 'resume') { throw 'Use -Until only with an explicitly authorized resume.' }
    if ($Until) {
        $resumeCode=@'
import json,sys,time
from datetime import datetime
from pathlib import Path
from vgc_pipeline.storage import atomic_json
root=Path.cwd();cfg=json.loads((root/sys.argv[1]).read_text());out=(root/cfg['run_directory']).resolve();out.relative_to(root/'artifacts')
deadline=datetime.fromisoformat(sys.argv[2])
if deadline.tzinfo is None:raise ValueError('Include the HKT offset: e.g. 2026-11-25T09:00:00+08:00')
if deadline.timestamp()<=time.time():raise ValueError('Continuation deadline must be in the future')
atomic_json(out/'window.json',{'pause_at_unix':deadline.timestamp(),'pause_at_hkt':deadline.isoformat(),'origin':'Explicit manual continuation'})
'@
        & $pythonExe -c $resumeCode $Config $Until
        if ($LASTEXITCODE -ne 0) { throw 'Could not set the authorized continuation window.' }
    }
    if ($Action -in @('start','resume')) {
        & $pythonExe -m vgc_pipeline.stage6 resume --config $Config
        if ($LASTEXITCODE -ne 0) { throw 'Resume refused; inspect the authorized window.' }
        $profile=Get-Content -LiteralPath (Join-Path $taskRoot $Config) -Raw | ConvertFrom-Json
        $runRoot=[IO.Path]::GetFullPath((Join-Path $taskRoot $profile.run_directory))
        if (!$runRoot.StartsWith($taskRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Run directory must stay inside the project.' }
        $active=$false
        $supervisorPath=Join-Path $runRoot 'supervisor.json'
        if (Test-Path -LiteralPath $supervisorPath) {
            $saved=Get-Content -LiteralPath $supervisorPath -Raw | ConvertFrom-Json
            $age=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$saved.updated_at_unix
            $active=($age -lt 15 -and $saved.state -notin @('failed','stopped','paused_deadline','pilot_complete'))
        }
        if (!$active) {
            $runner=Start-Process -FilePath $pythonExe -ArgumentList @('-u','-m','vgc_pipeline.stage6_supervisor','--config',$Config) -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'supervisor-console.log') -RedirectStandardError (Join-Path $runRoot 'supervisor-error.log') -PassThru
            Write-Output "Started local OTS/BO3 supervisor $($runner.Id)."
        } else { Write-Output 'Resume requested from the existing supervisor.' }
    } else {
        & $pythonExe -m vgc_pipeline.stage6 $Action --config $Config
        if ($LASTEXITCODE -ne 0) { throw 'Stage-six control failed.' }
    }
} finally { Pop-Location }
