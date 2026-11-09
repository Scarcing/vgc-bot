param(
    [ValidateSet('start','status','pause','resume','stop','validate')]
    [string]$Action = 'status',
    [int]$Games = 100,
    [ValidateSet('stage5','stage4','stage3','stage2','pilot')]
    [string]$Profile = 'stage5'
)
$ErrorActionPreference = 'Stop'
if ($Profile -eq 'stage5') {
    if ($Action -eq 'validate') { throw 'Use tests/test_stage5.py and the separate bounded integration profile for validation.' }
    & (Join-Path $PSScriptRoot 'stage5.ps1') -Action $Action
    return
}
if ($Profile -eq 'stage4') {
    if ($Action -eq 'validate') { throw 'Use stage-four offline tests and the bounded pilot for validation.' }
    & (Join-Path $PSScriptRoot 'stage4.ps1') -Action $Action
    return
}
if ($Profile -eq 'stage3') {
    if ($Action -eq 'validate') { throw 'Use a separate stage-three verification configuration for simulation checks.' }
    & (Join-Path $PSScriptRoot 'stage3.ps1') -Action $Action
    return
}
if ($Profile -eq 'stage2') {
    & (Join-Path $PSScriptRoot 'stage2.ps1') -Action $Action
    return
}
$projectRoot = $PSScriptRoot
$projectPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $projectPython)) { throw 'Project Python environment missing.' }
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq 'start') {
        $runDirectory = Join-Path $projectRoot 'artifacts\pipeline'
        New-Item -ItemType Directory -Force -Path $runDirectory | Out-Null
        $statusFile = Join-Path $runDirectory 'status.json'
        $statusCandidates = @($statusFile, (Join-Path $runDirectory 'status-fallback.json')) | ForEach-Object {
            if (Test-Path -LiteralPath $_) { Get-Content -LiteralPath $_ -Raw | ConvertFrom-Json }
        }
        $oldStatus = $statusCandidates | Sort-Object updated_at_unix -Descending | Select-Object -First 1
        if ($oldStatus) {
            if ($oldStatus.pid -and (Get-Process -Id $oldStatus.pid -ErrorAction SilentlyContinue)) {
                throw 'Pipeline process already exists. Use status or resume.'
            }
        }
        $process = Start-Process -FilePath $projectPython -ArgumentList @('-u','-m','vgc_pipeline','run') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runDirectory 'console.log') -RedirectStandardError (Join-Path $runDirectory 'error.log') -PassThru
        Write-Output "Started local pipeline process $($process.Id). Use .\pipeline.ps1 status."
    } elseif ($Action -eq 'validate') {
        & $projectPython -u -m vgc_pipeline validate --games $Games
        if ($LASTEXITCODE -ne 0) { throw 'Pipeline validation failed.' }
    } else {
        & $projectPython -m vgc_pipeline $Action
        if ($LASTEXITCODE -ne 0) { throw "Pipeline command failed: $Action" }
    }
} finally {
    Pop-Location
}
