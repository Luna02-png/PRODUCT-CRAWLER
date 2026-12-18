@echo off
rem Cho worker TU BAT moi khi mo may (chay ngam), roi bat ngay bay gio.
cd /d "%~dp0.."
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
> "%STARTUP%\ProductCrawlerWorker.vbs" echo CreateObject("WScript.Shell").Run """%CD%\start_worker.vbs""", 0, False
if errorlevel 1 (echo Khong ghi duoc vao thu muc Startup. & pause & exit /b 2)
echo Da cai tu khoi dong: %STARTUP%\ProductCrawlerWorker.vbs
call "%CD%\start_worker.bat"
