param([switch]$Fix)
$ErrorActionPreference = 'Stop'
Write-Host 'Kylin build kit self-check' -ForegroundColor Cyan
$ok = $true

function CheckFile($name, $path) {
    if (Test-Path $path) { Write-Host "OK  $name" -ForegroundColor Green }
    else { Write-Host "MISS $name -> $path" -ForegroundColor Red; $script:ok = $false }
}

function CheckCmd($name) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { Write-Host "OK  $name -> $($cmd.Source)" -ForegroundColor Green }
    else { Write-Host "MISS $name -> 不在 PATH" -ForegroundColor Red; $script:ok = $false }
}

CheckCmd 'python'
CheckCmd 'ssh'
CheckCmd 'scp'
CheckCmd 'tar'
CheckFile 'config.json' 'config.json'
CheckFile 'x86 image' 'vm/bionic-amd64.img'
CheckFile 'ARM image' 'vm/bionic-arm64.qcow2'
CheckFile 'ARM BIOS' 'vm/edk2-aarch64-code.fd'
CheckFile 'SSH key' 'keys/id_ed25519'

if (-not $ok) {
    Write-Host 'Some prerequisites are missing. See README.md.' -ForegroundColor Yellow
    exit 1
}

if (Test-Path 'config.json') {
    python build.py --check
}
Write-Host 'Environment looks ready.' -ForegroundColor Green
