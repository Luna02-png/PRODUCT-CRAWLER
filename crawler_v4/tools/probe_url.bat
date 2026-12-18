@echo off
cd /d "%~dp0.."
call "%CD%\config.bat"
set "URL=%~1"
if "%URL%"=="" set /p "URL=Dan link web moi can kiem tra: "
"%PY%" run.py probe "%URL%"
echo.
echo Gui file trong thu muc logs\probe_*.txt cho Claude de chinh sites.json.
pause
