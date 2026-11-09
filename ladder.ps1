param([ValidateSet('status','pause','resume','stop')][string]$Action='status')
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try { & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -m vgc_pipeline.ladder_schedule5 $Action } finally { Pop-Location }
