param(
    [ValidateSet('base', 'small', 'id-en', 'en-id', 'laughter')][string[]]$Models = @('base', 'laughter'),
    [switch]$SkipModels,
    [switch]$ModelsOnly
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = '1'

function Invoke-Checked {
    param([string]$Command, [string[]]$Arguments)
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command gagal (kode $LASTEXITCODE)." }
}

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!$ModelsOnly) {
    if (!(Test-Path -LiteralPath $python)) {
        $managed = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot '.tools\python') -Directory -Filter 'cpython-3.11*' -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($managed) { Invoke-Checked (Join-Path $managed.FullName 'python.exe') @('-m', 'venv', '.venv') }
        else { Invoke-Checked 'py.exe' @('-3.11', '-m', 'venv', '.venv') }
    }
    Invoke-Checked $python @('-c', 'import sys; assert sys.version_info[:2] == (3, 11), "Clipper membutuhkan Python 3.11"')
    Invoke-Checked $python @('-m', 'ensurepip', '--upgrade')
    Invoke-Checked $python @('-m', 'pip', 'install', '--cache-dir', '.cache\pip', '-r', 'backend\requirements.txt')
    Invoke-Checked $python @('-m', 'backend.check_setup')
    Push-Location -LiteralPath (Join-Path $PSScriptRoot 'frontend')
    try {
        Invoke-Checked 'npm.cmd' @('ci', '--cache', '..\.cache\npm', '--no-audit', '--no-fund')
        Invoke-Checked 'npm.cmd' @('run', 'build')
    } finally { Pop-Location }
}

if (!$SkipModels) {
    if (!(Test-Path -LiteralPath $python)) { throw 'Jalankan .\setup.ps1 terlebih dahulu.' }
    if ($Models -contains 'id-en' -or $Models -contains 'en-id') {
        Invoke-Checked $python @('-m', 'pip', 'install', '--cache-dir', '.cache\pip', '-r', 'backend\requirements-translation.txt')
    }
    Invoke-Checked $python (@('-m', 'backend.inference', 'download') + $Models)
}
Write-Host 'Jalankan .\start-local.ps1 untuk membuka Clipper.'
