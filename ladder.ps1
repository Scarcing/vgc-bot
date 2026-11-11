param([ValidateSet('status','pause','resume','stop')][string]$Action='status', [string]$Config='configs/ladder-20261109-stage5.json')
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try { & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -m vgc_pipeline.ladder_schedule5 $Action --config $Config } finally { Pop-Location }
