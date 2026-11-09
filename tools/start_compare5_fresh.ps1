$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
$runRoot=Join-Path $projectRoot 'artifacts\compare5-20261106'
$pythonExe=Join-Path $projectRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $projectRoot
try {
    & $pythonExe -u -m vgc_pipeline.compare5_fresh --config configs/compare5-20261106.json 1>> (Join-Path $runRoot 'console.log') 2>> (Join-Path $runRoot 'error.log')
    exit $LASTEXITCODE
} finally { Pop-Location }
