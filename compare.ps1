param([ValidateSet('start','status','pause','resume','stop')][string]$Action='status', [string]$Config='configs/compare5-20261104.json')
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $python=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $settings=Get-Content -LiteralPath (Join-Path $PSScriptRoot $Config) -Raw | ConvertFrom-Json
    $runPath=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot $settings.run_directory))
    if (!$runPath.StartsWith($PSScriptRoot+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) { throw 'Comparison results must stay inside the project.' }
    if ($Action -eq 'start') {
        # Start never releases a saved scheduled or manual pause.
        $configPath=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot $Config))
        $process=Start-Process -FilePath $python -ArgumentList @('-u','-m','vgc_pipeline.compare5_supervisor','--config',('"'+$configPath+'"')) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runPath 'supervisor-console.log') -RedirectStandardError (Join-Path $runPath 'supervisor-error.log') -PassThru
        Write-Output "Started local comparison supervisor $($process.Id)."
    } else {
        & $python -m vgc_pipeline.compare5 $Action --config $Config
        if ($LASTEXITCODE -ne 0) { throw 'Comparison control failed.' }
    }
} finally { Pop-Location }
