param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status')
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$projectPython=Join-Path $projectRoot '.venv\Scripts\python.exe'
$runDirectory=Join-Path $projectRoot 'artifacts\stage3'
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq 'start') {
        New-Item -ItemType Directory -Force -Path $runDirectory | Out-Null
        $config=Get-Content -LiteralPath (Join-Path $projectRoot 'configs\stage3.json') -Raw | ConvertFrom-Json
        if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge $config.window_end_unix) { throw 'The authorized training window has ended.' }
        foreach ($name in @('status.json','status-fallback.json')) {
            $path=Join-Path $runDirectory $name
            if (Test-Path -LiteralPath $path) {
                $state=Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
                if ($state.pid -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$state.updated_at_unix) -lt 15 -and (Get-Process -Id $state.pid -ErrorAction SilentlyContinue)) {
                    throw 'Stage-three trainer is already running. Use status or resume.'
                }
            }
        }
        $power=& nvidia-smi --id=0 --query-gpu=power.limit --format=csv,noheader,nounits
        if ($LASTEXITCODE -ne 0 -or [double]$power -gt 321) { throw 'Apply the 320 W driver cap before starting.' }
        $process=Start-Process -FilePath $projectPython -ArgumentList @('-u','-m','vgc_pipeline.stage3','run') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runDirectory 'console.log') -RedirectStandardError (Join-Path $runDirectory 'error.log') -PassThru
        Write-Output "Started local stage-three trainer $($process.Id). Check .\pipeline.ps1 status for progress or resource pauses."
    } else {
        $controlCode=@'
import json,sys,time
from pathlib import Path
from vgc_pipeline.storage import atomic_json,latest_status
run=Path(sys.argv[1]);action=sys.argv[2]
if action=='status':
    state=latest_status(run/'status.json')
    if 'updated_at_unix' in state:state['heartbeat_age_seconds']=round(time.time()-state['updated_at_unix'],1)
    print(json.dumps(state,indent=2))
else:
    atomic_json(run/'control.json',{'action':'run' if action=='resume' else action,'requested_at':time.time()})
    print('Control requested; check status for acknowledgement.')
'@
        & $projectPython -c $controlCode $runDirectory $Action
        if ($LASTEXITCODE -ne 0) { throw 'Stage-three control command failed.' }
    }
} finally { Pop-Location }
