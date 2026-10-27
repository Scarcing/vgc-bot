param(
    [ValidateSet('start','status','pause','resume','stop','validate')]
    [string]$Action = 'status',
    [int]$Batches = 10
)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$projectPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
$runDirectory = Join-Path $projectRoot 'artifacts\stage2'
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq 'start') {
        New-Item -ItemType Directory -Force -Path $runDirectory | Out-Null
        foreach ($statusName in @('status.json','status-fallback.json')) {
            $statusPath = Join-Path $runDirectory $statusName
            if (Test-Path -LiteralPath $statusPath) {
                $oldStatus = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
                if ($oldStatus.pid -and (Get-Process -Id $oldStatus.pid -ErrorAction SilentlyContinue)) {
                    throw 'Stage-two process already exists. Use status or resume.'
                }
            }
        }
        $observedPower = & nvidia-smi --id=0 --query-gpu=power.limit --format=csv,noheader,nounits
        if ($LASTEXITCODE -ne 0 -or [double]$observedPower -gt 321) {
            throw 'Apply the 320 W cap first: run tools\gpu-limits.ps1 as administrator.'
        }
        $process = Start-Process -FilePath $projectPython -ArgumentList @('-u','-m','vgc_pipeline.stage2','run') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runDirectory 'console.log') -RedirectStandardError (Join-Path $runDirectory 'error.log') -PassThru
        Write-Output "Started local stage-two process $($process.Id). Use .\stage2.ps1 status."
    } elseif ($Action -eq 'validate') {
        throw 'Use a separate validation config/run directory; see docs/STAGE2.md.'
    } else {
        & $projectPython -m vgc_pipeline.stage2 $Action
        if ($LASTEXITCODE -ne 0) { throw "Stage-two command failed: $Action" }
    }
} finally {
    Pop-Location
}
