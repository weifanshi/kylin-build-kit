param([switch]$Fix)
$ErrorActionPreference = 'Stop'
Write-Host 'Kylin build kit self-check' -ForegroundColor Cyan
$ok = $true

function Check($name, $path) {
    if (Test-Path $path) { Write-Host "OK  $name" -ForegroundColor Green }
    else { Write-Host "MISS $name -> $path" -ForegroundColor Red; $script:ok = $false }
}

Check 'python' (Get-Command python -ErrorAction SilentlyContinue)
Check 'ssh' (Get-Command ssh -ErrorAction SilentlyContinue)
Check 'scp' (Get-Command scp -ErrorAction SilentlyContinue)
Check 'tar' (Get-Command tar -ErrorAction SilentlyContinue)
Check 'config.json' 'config.json'
Check 'x86 image' 'vm/bionic-amd64.img'
Check 'ARM image' 'vm/bionic-arm64.qcow2'
Check 'ARM BIOS' 'vm/edk2-aarch64-code.fd'
Check 'SSH key' 'keys/id_ed25519'

if (-not $ok) {
    Write-Host 'Some prerequisites are missing. See README.md.' -ForegroundColor Yellow
    exit 1
}

if (Test-Path 'config.json') {
    python build.py --check
}
Write-Host 'Environment looks ready.' -ForegroundColor Green
