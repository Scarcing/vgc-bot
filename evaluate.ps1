param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status',
    [ValidateSet('stage2','pilot')][string]$Profile='stage2')
$ErrorActionPreference='Stop'
$projectRoot=$PSScriptRoot
$projectPython=Join-Path $projectRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $projectRoot
try {
    $evaluationModule = if ($Profile -eq 'stage2') { 'vgc_pipeline.evaluate_stage2' } else { 'vgc_pipeline.evaluate' }
    if ($Action -eq 'start') {
        $outputDirectory=Join-Path $projectRoot $(if ($Profile -eq 'stage2') { 'artifacts\stage2-evaluation' } else { 'artifacts\evaluation' })
        New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null
        $process=Start-Process -FilePath $projectPython -ArgumentList @('-u','-m',$evaluationModule,'run') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $outputDirectory 'console.log') -RedirectStandardError (Join-Path $outputDirectory 'error.log') -PassThru
        Write-Output "Started frozen offline evaluation process $($process.Id)."
    } else { & $projectPython -m $evaluationModule $Action }
} finally { Pop-Location }
