@echo off
cd /d "%~dp0"
call config.bat
set PYTHONUTF8=1
chcp 65001 >nul
"%PY%" nhap_taobao_chrome.py
pause
