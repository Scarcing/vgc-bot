param([ValidateSet('status','pause','resume','stop')][string]$Action='status', [string]$Config='configs/ladder-20261113-stage5-adapted.json')
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try { & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -m vgc_pipeline.ladder_schedule5 $Action --config $Config } finally { Pop-Location }
