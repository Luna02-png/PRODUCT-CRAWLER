@echo off
cd /d "%~dp0.."
call "%CD%\config.bat"
rem Chi dung 1 lan de dang nhap tangma. Muon dang nhap web khac: login_browser.bat https://web-khac.com
set "URL=%~1"
if "%URL%"=="" set "URL=https://acc.tangma2088.com/"
echo Dang mo %URL% ...
"%PY%" run.py login "%URL%"
pause
