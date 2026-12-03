param([Parameter(Mandatory = $true)][System.Net.IPAddress]$NetBirdIp)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$address = $NetBirdIp.GetAddressBytes()
if ($address.Length -ne 4 -or $address[0] -ne 100 -or $address[1] -lt 64 -or $address[1] -gt 127) {
    throw 'Masukkan alamat IPv4 NetBird laptop host dari rentang 100.64.0.0/10.'
}
$interface = Get-NetIPAddress -IPAddress $NetBirdIp.IPAddressToString -AddressFamily IPv4 -ErrorAction SilentlyContinue
if (!$interface) { throw 'Alamat ini belum aktif di laptop. Periksa netbird status.' }

$env:CLIPPER_NETBIRD_IP = $NetBirdIp.IPAddressToString
$bundled = Join-Path $PSScriptRoot '.tools\caddy\caddy.exe'
$caddy = if (Test-Path -LiteralPath $bundled) { $bundled } else { (Get-Command caddy.exe -ErrorAction Stop).Source }
& $caddy validate --config .\Caddyfile --adapter caddyfile
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "Proxy Clipper | http://${NetBirdIp}:8080 | Ctrl+C untuk berhenti"
& $caddy run --config .\Caddyfile --adapter caddyfile
exit $LASTEXITCODE
