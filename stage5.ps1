param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status', [string]$Config='configs/stage5-20261030.json')
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$projectPython=Join-Path $projectRoot '.venv\Scripts\python.exe'
$resolvedConfig=[IO.Path]::GetFullPath((Join-Path $projectRoot $Config))
$profileSettings=Get-Content -LiteralPath $resolvedConfig -Raw | ConvertFrom-Json
$runDirectory=[IO.Path]::GetFullPath((Join-Path $projectRoot $profileSettings.run_directory))
if (!$runDirectory.StartsWith($projectRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Run directory must stay inside the project.' }
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq 'start') {
        $supervisorModule='vgc_pipeline.stage5_supervisor'
        if ($profileSettings.window_end_unix) {
            if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge $profileSettings.window_end_unix) { throw 'The authorized training window has ended.' }
            $controllerHash=(Get-FileHash -LiteralPath (Join-Path $projectRoot 'vgc_pipeline\stage5_supervisor.py') -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($controllerHash -ne $profileSettings.window_controller_sha256) { throw 'Window supervisor differs from the prepared run fingerprint.' }
            $supervisorModule='vgc_pipeline.stage5_supervisor'
        }
        New-Item -ItemType Directory -Force -Path $runDirectory | Out-Null
        $savedStatus=Join-Path $runDirectory 'status.json'
        if (Test-Path -LiteralPath $savedStatus) {
            $saved=Get-Content -LiteralPath $savedStatus -Raw | ConvertFrom-Json
            if ($saved.training_decisions -ge $profileSettings.pilot_training_decisions) { throw 'This bounded run reached its decision cap. Use a separately prepared continuation profile.' }
        }
        foreach ($name in @('status.json','supervisor.json')) {
            $path=Join-Path $runDirectory $name
            if (Test-Path -LiteralPath $path) {
                $state=Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
                if ($state.pid -and ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$state.updated_at_unix) -lt 15 -and (Get-Process -Id $state.pid -ErrorAction SilentlyContinue)) {
                    throw 'Stage-five process is already active.'
                }
            }
        }
        $power=& nvidia-smi --id=0 --query-gpu=power.limit --format=csv,noheader,nounits
        if ($LASTEXITCODE -ne 0) { throw 'GPU monitoring is unavailable.' }
        if ([double]$power -gt 321) {
            Write-Warning 'Starting resource-paused until the existing 320 W driver cap is restored. The trainer enforces this before rollouts and optimizer work.'
        }
        $quotedConfig='"'+$resolvedConfig+'"'
        $process=Start-Process -FilePath $projectPython -ArgumentList @('-u','-m',$supervisorModule,'--config',$quotedConfig) -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runDirectory 'supervisor-console.log') -RedirectStandardError (Join-Path $runDirectory 'supervisor-error.log') -PassThru
        Write-Output "Started bounded local stage-five supervisor $($process.Id); session cap $($profileSettings.maximum_session_seconds) seconds."
    } else {
        $controlCode=@'
import json,sys,time,psutil
from pathlib import Path
from vgc_pipeline.storage import atomic_json,latest_status
run=Path(sys.argv[1]);action=sys.argv[2]
if action=='status':
    state=latest_status(run/'status.json')
    if state.get('state')=='not_started' and (run/'preparation.json').exists():
        state['state']='prepared_not_started';state['preparation']=json.loads((run/'preparation.json').read_text())
    if 'updated_at_unix' in state:state['heartbeat_age_seconds']=round(time.time()-state['updated_at_unix'],1)
    # The shell sandbox may hide a trainer launched outside it. A fresh heartbeat
    # and the supervisor are authoritative; PID visibility alone is not.
    if state.get('pid') and state.get('state') not in ('stage_complete','pilot_complete','window_complete','stopped','failed') and state.get('heartbeat_age_seconds',999)>120:
        state['saved_state']=state.get('state');state['state']='not_running_or_unresponsive'
    supervisors=[]
    for path in (run/'supervisor.json',run/'window-supervisor-fallback.json'):
        try:supervisors.append(json.loads(path.read_text()))
        except (OSError,ValueError):pass
    if supervisors:
        supervisor=max(supervisors,key=lambda s:s.get('updated_at_unix',0));state['supervisor']=supervisor
        if supervisor.get('state') in ('recovering','failed','stopped','window_complete') and supervisor.get('updated_at_unix',0)>=state.get('updated_at_unix',0):
            state['saved_state']=state.get('state');state['state']=supervisor['state'];state['reason']=supervisor.get('reason',state.get('reason'))
    print(json.dumps(state,indent=2))
else:
    atomic_json(run/'control.json',{'action':'run' if action=='resume' else action,'requested_at':time.time()})
    print('Control requested; check status for acknowledgement.')
'@
        & $projectPython -c $controlCode $runDirectory $Action
    }
} finally { Pop-Location }
