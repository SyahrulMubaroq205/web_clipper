$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Lingkungan Python belum siap. Jalankan .\setup.ps1 dulu.'
}
if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'frontend\dist\index.html'))) {
    throw 'Build editor belum tersedia. Jalankan .\setup.ps1 dulu.'
}

[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = '1'
Write-Host 'Clipper Studio | http://127.0.0.1:8000 | Ctrl+C untuk berhenti'
& $python -m backend.launcher
exit $LASTEXITCODE
