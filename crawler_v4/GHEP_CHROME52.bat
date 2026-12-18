@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
".venv\Scripts\python.exe" ghep_chrome52.py
pause
