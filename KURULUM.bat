@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title Minecraft ModSync - Tek Tikla Kurulum
cd /d "%~dp0"

:MENU
cls
echo ============================================================
echo        MINECRAFT MODSYNC - TEK TIKLA KURULUM SIHIRBAZI
echo ============================================================
echo.
echo   [1] Oyuncu Kurulumu  (Masaustune kisayol kur ve hemen ac)
echo   [2] Sunucu Kurulumu  (Ayarla, port ac ve servisi baslat)
echo   [3] ModSync.exe Uret (Arkadaslara atmak icin tek dosya .exe)
echo   [4] Cikis
echo.
set /p "SECIM=Seciminiz (1-4): "

if "%SECIM%"=="1" goto PLAYER_SETUP
if "%SECIM%"=="2" goto SERVER_SETUP
if "%SECIM%"=="3" goto BUILD_EXE
if "%SECIM%"=="4" exit /b 0
goto MENU

:: ============================================================
:: PYTHON KONTROLU VE OTOMATIK KURULUM
:: ============================================================
:ENSURE_PYTHON
python --version >nul 2>&1
if %errorlevel%==0 exit /b 0

echo.
echo [!] Python kurulu degil. Winget ile otomatik kuruluyor...
winget --version >nul 2>&1
if not %errorlevel%==0 (
    echo [HATA] Winget bulunamadi. Lutfen https://www.python.org/downloads/ adresinden Python 3 kurun.
    pause
    exit /b 1
)
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
echo.
echo [!] Python kuruldu. Lutfen bu pencereyi kapatip KURULUM.bat dosyasini tekrar calistirin.
pause
exit /b 1

:: ============================================================
:: [1] OYUNCU KURULUMU
:: ============================================================
:PLAYER_SETUP
call :ENSURE_PYTHON
if errorlevel 1 goto MENU

echo.
echo --- OYUNCU KURULUMU ---
set "DEF_URL=http://mcgraw-jc.tun.ply.gg"
set /p "SRV_URL=Sunucu adresi [Bos birak = %DEF_URL%]: "
if "%SRV_URL%"=="" set "SRV_URL=%DEF_URL%"

set /p "API_KEY=API Anahtari (Yoksa bos birakip Enter): "

echo.
echo [1/3] Ayarlar kaydediliyor...
python -c "import json, pathlib; p=pathlib.Path(r'%~dp0client\client_config.json'); d=json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}; d['server_url']=r'%SRV_URL%'; d['api_key']=r'%API_KEY%'; p.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding='utf-8')"

echo [2/3] Masaustune 'Minecraft ModSync' kisayolu olusturuluyor...
for /f "delims=" %%P in ('where pythonw 2^>nul') do (
    set "PYTHONW_PATH=%%P"
    goto :FOUND_PYTHONW
)
for /f "delims=" %%P in ('where python 2^>nul') do (
    set "PYTHONW_PATH=%%P"
    goto :FOUND_PYTHONW
)
:FOUND_PYTHONW

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "$sc = $ws.CreateShortcut((Join-Path $desktop 'Minecraft ModSync.lnk')); " ^
  "$sc.TargetPath = '%PYTHONW_PATH%'; " ^
  "$sc.Arguments = '\"%~dp0client\mod_sync_app.py\"'; " ^
  "$sc.WorkingDirectory = '%~dp0client'; " ^
  "$sc.Description = 'Minecraft ModSync - Tek Tikla Mod Esitleme'; " ^
  "$sc.Save()"

echo [3/3] Kurulum tamamlandi! Uygulama aciliyor...
start "" "%PYTHONW_PATH%" "%~dp0client\mod_sync_app.py"
timeout /t 2 >nul
exit /b 0

:: ============================================================
:: [2] SUNUCU KURULUMU
:: ============================================================
:SERVER_SETUP
call :ENSURE_PYTHON
if errorlevel 1 goto MENU

echo.
echo --- SUNUCU KURULUMU ---
set "S_NAME=Bizim Minecraft Sunucusu"
set /p "IN_NAME=Sunucu adi [%S_NAME%]: "
if not "%IN_NAME%"=="" set "S_NAME=%IN_NAME%"

set "S_MC=1.20.1"
set /p "IN_MC=Minecraft surumu [%S_MC%]: "
if not "%IN_MC%"=="" set "S_MC=%IN_MC%"

set "S_PORT=8085"
set /p "IN_PORT=Mod dagitim portu [%S_PORT%]: "
if not "%IN_PORT%"=="" set "S_PORT=%IN_PORT%"

set "S_MODS=./mods"
set /p "IN_MODS=Minecraft sunucu mods klasoru yolu [%S_MODS%]: "
if not "%IN_MODS%"=="" set "S_MODS=%IN_MODS%"

set "S_KEY="
set /p "S_KEY=API Anahtari / Sifre (Istege bagli, bos = sifresiz): "

echo.
echo [1/3] server_config.json olusturuluyor...
python -c "import json, pathlib; p=pathlib.Path(r'%~dp0server\server_config.json'); cfg={'host':'0.0.0.0','port':int(r'%S_PORT%'),'server_name':r'%S_NAME%','mc_version':r'%S_MC%','loader':'Forge / Fabric','mods_dir':r'%S_MODS%','client_only_dir':'./client_mods','api_key':r'%S_KEY%','exclude_patterns':['*-server.jar','spark-*-bukkit.jar','Chunky-*.jar']}; p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding='utf-8')"

echo [2/3] Windows Guvenlik Duvari kurali ekleniyor (TCP %S_PORT%)...
netsh advfirewall firewall show rule name="Minecraft ModSync (%S_PORT%)" >nul 2>&1
if not %errorlevel%==0 (
    netsh advfirewall firewall add rule name="Minecraft ModSync (%S_PORT%)" dir=in action=allow protocol=TCP localport=%S_PORT% >nul 2>&1
    if !errorlevel!==0 (
        echo       Port %S_PORT% guvenlik duvarinda acildi.
    ) else (
        echo       [Not] Guvenlik duvari kurali icin yonetici izni gerekli.
        echo             Gerekirse KURULUM.bat dosyasina sag tiklayip 'Yonetici olarak calistir' secin.
    )
) else (
    echo       Port %S_PORT% kurali zaten mevcut.
)

echo [3/3] Masaustune 'ModSync Sunucu Baslat' kisayolu olusturuluyor...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "$sc = $ws.CreateShortcut((Join-Path $desktop 'ModSync Sunucu Baslat.lnk')); " ^
  "$sc.TargetPath = '%~dp0server\start_server.bat'; " ^
  "$sc.WorkingDirectory = '%~dp0server'; " ^
  "$sc.Description = 'Minecraft ModSync Dagitim Sunucusu'; " ^
  "$sc.Save()"

echo.
echo Kurulum tamamlandi! Mod dagitim sunucusu baslatiliyor...
echo.
call "%~dp0server\start_server.bat"
exit /b 0

:: ============================================================
:: [3] TEK DOSYA .EXE URETME
:: ============================================================
:BUILD_EXE
call :ENSURE_PYTHON
if errorlevel 1 goto MENU

echo.
echo --- ARKADASLAR ICIN TEK DOSYA MODSYNC.EXE URETME ---
set /p "EXE_URL=Arkadaslarin baglanacagi sunucu adresi [Bos = http://mcgraw-jc.tun.ply.gg]: "
if not "%EXE_URL%"=="" (
    python -c "import pathlib, re; p=pathlib.Path(r'%~dp0client\mod_sync_app.py'); s=p.read_text(encoding='utf-8'); s=re.sub(r'DEFAULT_SERVER_URL = \".*?\"', 'DEFAULT_SERVER_URL = \"' + r'%EXE_URL%' + '\"', s, count=1); p.write_text(s, encoding='utf-8')"
)
set /p "EXE_KEY=API Anahtari (Yoksa bos birakip Enter): "
if not "%EXE_KEY%"=="" (
    python -c "import pathlib, re; p=pathlib.Path(r'%~dp0client\mod_sync_app.py'); s=p.read_text(encoding='utf-8'); s=re.sub(r'DEFAULT_API_KEY = \".*?\"', 'DEFAULT_API_KEY = \"' + r'%EXE_KEY%' + '\"', s, count=1); p.write_text(s, encoding='utf-8')"
)

call "%~dp0client\build_exe.bat"
goto MENU
