@echo off
setlocal
cd /d "%~dp0.."
call "%CD%\config.bat"
if not exist "%PY%" (echo Chua cai dat. Chay tools\install_once.bat truoc. & pause & exit /b 2)
if not exist "%CRED%" (echo Khong thay file key Google: %CRED% & pause & exit /b 2)
echo [CRAWLER V4] Worker chay LIEN TUC: bam menu tren Google Sheet la tu quet, khong can mo lai file nay.
echo Dong cua so nay = tat worker. Muon chay ngam + tu bat khi mo may: tools\install_autostart.bat
"%PY%" run.py run --sheet-id "%SID%" --credentials "%CRED%" --watch %*
set "EXITCODE=%ERRORLEVEL%"
if "%EXITCODE%"=="3" echo.& echo Worker DANG CHAY NGAM roi. Chi can bam menu tren Google Sheet, khong can mo file nay.
echo Ket thuc (ma %EXITCODE%).
pause
exit /b %EXITCODE%
