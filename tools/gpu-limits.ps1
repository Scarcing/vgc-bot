param([ValidateRange(250,360)][int]$Watts = 320)
$ErrorActionPreference = 'Stop'
# NVIDIA requires administrator privileges. No clocks or voltage are changed.
$smi = (Get-Command nvidia-smi.exe -ErrorAction Stop).Source
& $smi --id=0 "--power-limit=$Watts"
if ($LASTEXITCODE -ne 0) { throw 'NVIDIA refused the power limit.' }
$observed = & $smi --id=0 --query-gpu=power.limit --format=csv,noheader,nounits
if ([math]::Abs([double]$observed - $Watts) -gt 1) { throw 'Power limit verification failed.' }
Write-Output "Verified GPU 0 driver power limit: $observed W"
