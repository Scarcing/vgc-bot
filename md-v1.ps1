param([ValidateSet('status','pause','resume','stop')][string]$Action='status',
      [ValidateSet('cts','ots')][string]$Mode='cts', [string]$Until='', [string]$Config='')
$ErrorActionPreference='Stop'
$taskRoot=$PSScriptRoot
$pythonExe=Join-Path $taskRoot '.venv\Scripts\python.exe'
$activeFile=Join-Path $taskRoot 'configs\md-v1-active.json'
if (!$Config -and (Test-Path -LiteralPath $activeFile)) {
    $activeProfiles=Get-Content -LiteralPath $activeFile -Raw | ConvertFrom-Json
    $Config=$activeProfiles.$Mode
}
$configPath=if ($Config) { $Config } else { 'configs/md-v1-'+$Mode+'.json' }
$profile=Get-Content -LiteralPath (Join-Path $taskRoot $configPath) -Raw | ConvertFrom-Json
if ($profile.mode -ne $Mode) { throw 'Requested mode does not match the selected profile.' }
$trainerModule=if ($profile.trainer_module) { $profile.trainer_module } else { 'vgc_pipeline.md_v1' }
Push-Location -LiteralPath $taskRoot
try {
    if ($Until -and $Action -ne 'resume') { throw 'Supply a new authorized deadline only with resume.' }
    if ($Action -eq 'resume') {
        $resumeCode=@'
import json,sys,time
from datetime import datetime
from pathlib import Path
from vgc_pipeline.storage import atomic_json,latest_status
root=Path.cwd();mode=sys.argv[1];cfg=json.loads((root/sys.argv[3]).read_text());out=(root/cfg['run_directory']).resolve();out.relative_to(root/'artifacts')
if mode=='ots':
    cts=latest_status(root/'artifacts/md-v1-cts-20261208/status.json')
    if not cts.get('optimizer_updates',0):raise RuntimeError('CTS must train first, as requested by the user')
if not sys.argv[2]:raise RuntimeError('An explicitly authorized deadline is required: -Until YYYY-MM-DDTHH:MM:SS+08:00')
deadline=datetime.fromisoformat(sys.argv[2])
if deadline.tzinfo is None or deadline.timestamp()<=time.time():raise ValueError('Provide a future deadline including the +08:00 HKT offset')
other='ots' if mode=='cts' else 'cts';active=root/'configs/md-v1-active.json';profiles=json.loads(active.read_text()) if active.exists() else {};other_cfg=json.loads((root/profiles.get(other,'configs/md-v1-'+other+'.json')).read_text());state=latest_status(root/other_cfg['run_directory']/'status.json')
if state.get('state') in ('training','updating','initializing','evaluating','paused_resource','paused') and time.time()-state.get('updated_at_unix',0)<30:raise RuntimeError('Pause/stop the other version first; M-D versions run one at a time')
if latest_status(out/'status.json').get('training_decisions',0)>=cfg['pilot_training_decisions']:raise RuntimeError('Pilot decision budget already reached; prepare an explicit continuation profile')
atomic_json(out/'window.json',{'pause_at_unix':deadline.timestamp(),'pause_at_hkt':deadline.isoformat(),'origin':'Explicit user-authorized manual resume'})
atomic_json(out/'control.json',{'action':'run','origin':'explicit_manual_resume','requested_at':time.time()})
'@
        & $pythonExe -c $resumeCode $Mode $Until $configPath
        if ($LASTEXITCODE -ne 0) { throw 'M-D resume refused.' }
        $profile=Get-Content -LiteralPath (Join-Path $taskRoot $configPath) -Raw | ConvertFrom-Json
        $runRoot=[IO.Path]::GetFullPath((Join-Path $taskRoot $profile.run_directory))
        $supervisorFile=Join-Path $runRoot 'supervisor.json'
        if (Test-Path -LiteralPath $supervisorFile) {
            $supervisor=Get-Content -LiteralPath $supervisorFile -Raw | ConvertFrom-Json
            $age=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$supervisor.updated_at_unix
            if ($age -lt 15 -and $supervisor.state -notin @('failed','stopped','paused_deadline','paused_budget','pilot_complete')) {
                Write-Output 'Updated the authorized window and resumed the existing supervisor.'
                return
            }
        }
        # Created only by an explicit resume, never by preparation or status.
        $launcher=Join-Path $taskRoot 'tools\start_md_v1_window.ps1'
        $identity=[Security.Principal.WindowsIdentity]::GetCurrent().Name
        $taskName='VGC-Bot-MD-v1-'+$Mode.ToUpperInvariant()
        $taskAction=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "'+$launcher+'" -Mode '+$Mode+' -Config "'+$configPath+'"') -WorkingDirectory $taskRoot
        $trigger=New-ScheduledTaskTrigger -AtLogOn -User $identity
        $principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
        $settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $taskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Description ('Explicitly authorized M-D v1-'+$Mode+' feasibility training; respects saved pause controls and authorized deadline.') -Force | Out-Null
        Start-ScheduledTask -TaskName $taskName
        Write-Output "Started M-D v1-$Mode through Windows Task Scheduler."
    } else {
        & $pythonExe -m $trainerModule $Action --config $configPath
        if ($LASTEXITCODE -ne 0) { throw 'M-D control failed.' }
    }
} finally { Pop-Location }
