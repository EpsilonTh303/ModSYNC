@echo off
chcp 65001 >nul
title Minecraft Mod Dagitim Sunucusu
cd /d "%~dp0"
python mod_server.py
pause
