@echo off
rem Vong lap chay ngam (start_worker.vbs goi file nay, khong co cua so). Worker loi thi tu khoi dong lai sau 30 giay.
rem Ma thoat 3 = da co worker khac dang chay, 4 = ban da chay stop_worker.bat -> dung han.
cd /d "%~dp0.."
call "%CD%\config.bat"
if not exist logs mkdir logs
if not exist state mkdir state
rem Chi 1 vong lap: file service.lock bi giu suot luc chay, bat them lan nua thi khong mo duoc file -> thoat ngay.
2>nul (9>"state\service.lock" call :main)
exit /b

:main
rem Lenh tat cu (stop_worker.bat chay luc worker khong chay) se lam worker vua bat da tat -> xoa truoc khi bat
del "state\stop_worker.flag" 2>nul
:loop
"%PY%" run.py run --sheet-id "%SID%" --credentials "%CRED%" --watch >nul 2>>"logs\worker_service.log"
set "EC=%ERRORLEVEL%"
if %EC% GEQ 3 exit /b %EC%
>>"logs\worker_service.log" echo [%date% %time%] Worker thoat (ma %EC%), tu khoi dong lai sau 30 giay.
ping -n 31 127.0.0.1 >nul
rem Bam stop_worker.bat dung luc dang cho 30 giay -> cung dung han
if exist "state\stop_worker.flag" exit /b 4
goto loop
