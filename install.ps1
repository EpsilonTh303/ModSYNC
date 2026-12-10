$ErrorActionPreference = "Stop"

$InstallDir = Join-Path $env:LOCALAPPDATA "MinecraftModSync"
$ZipUrl = "https://github.com/EpsilonTh303/ModSYNC/archive/refs/heads/main.zip"
$TempZip = Join-Path $env:TEMP "ModSYNC-main.zip"
$TempExtract = Join-Path $env:TEMP "ModSYNC-extract"

Write-Host "============================================================" -ForegroundColor Green
Write-Host "   MINECRAFT MODSYNC - OTOMATIK INDIRME VE KURULUM" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green

Write-Host "[1/3] GitHub'dan en guncel surum indiriliyor..."
Invoke-WebRequest -Uri $ZipUrl -OutFile $TempZip -UseBasicParsing

Write-Host "[2/3] Dosyalar cikariliyor ($InstallDir)..."
if (Test-Path $TempExtract) { Remove-Item $TempExtract -Recurse -Force }
Expand-Archive -Path $TempZip -DestinationPath $TempExtract -Force

$ExtractedRoot = Join-Path $TempExtract "ModSYNC-main"
if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}
Copy-Item -Path (Join-Path $ExtractedRoot "*") -Destination $InstallDir -Recurse -Force

Remove-Item $TempZip -Force -ErrorAction SilentlyContinue
Remove-Item $TempExtract -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "[3/3] Kurulum sihirbazi baslatiliyor..." -ForegroundColor Cyan
Start-Process -FilePath (Join-Path $InstallDir "KURULUM.bat") -WorkingDirectory $InstallDir
