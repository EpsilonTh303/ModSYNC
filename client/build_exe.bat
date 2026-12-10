@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/3] PyInstaller kontrol ediliyor...
python -m pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo PyInstaller kuruluyor...
    python -m pip install pyinstaller
)

echo [2/3] ModSync.exe derleniyor...
python -m PyInstaller --noconfirm --onefile --windowed --name "ModSync" mod_sync_app.py

echo [3/3] Tamamlandi!
echo Hazir .exe dosyasi: "%~dp0dist\ModSync.exe"
echo Not: Arkadaslariniza dist\ModSync.exe dosyasini gondermeniz yeterli.
echo      Isterseniz ayni klasore client_config.json koyarak sunucu IP'sini hazir verebilirsiniz.
pause
