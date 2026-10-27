param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status')
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
$runRoot=Join-Path $projectRoot 'artifacts\live-stage4-20261026'
if($Action -eq 'start') {
    $settings=Get-Content (Join-Path $projectRoot 'configs\stage4-live-20261026.json') -Raw | ConvertFrom-Json
    if([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge $settings.deadline_unix){throw 'Authorized live window has ended.'}
    $statusPath=Join-Path $runRoot 'status.json'
    if(Test-Path $statusPath){
        $current=Get-Content $statusPath -Raw | ConvertFrom-Json
        if($current.state -notin @('stopped','window_complete','failed','blocked_external') -and [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()-$current.updated_at_unix -lt 30){throw 'Live runner already has a fresh heartbeat.'}
    }
    New-Item -ItemType Directory -Force -Path $runRoot | Out-Null
    $process=Start-Process -FilePath $pythonExe -ArgumentList @('-m','vgc_pipeline.live_window4') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runRoot 'output.log') -RedirectStandardError (Join-Path $runRoot 'error.log') -PassThru
    Write-Output "Started local live runner, launcher PID $($process.Id). Deadline: 26 October 2026 17:00 GMT+8."
} else {
    Push-Location $projectRoot
    try { & $pythonExe -m vgc_pipeline.live_stage4 $Action } finally { Pop-Location }
}
