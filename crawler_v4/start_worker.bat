@echo off
cd /d "%~dp0"
call "%~dp0config.bat"
if not exist "%PY%" (echo Chua cai dat. Chay tools\install_once.bat truoc. & pause & exit /b 2)
if not exist "%CRED%" (echo Khong thay file key Google: %CRED% & pause & exit /b 2)
wscript "%~dp0start_worker.vbs"
echo Da bat worker chay ngam. Tu gio chi can bam menu tren Google Sheet.
echo Kiem tra: menu PRODUCT CRAWLER ^> KIEM TRA WORKER. Tat: stop_worker.bat. Nhat ky: thu muc logs.
pause
