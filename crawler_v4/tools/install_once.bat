@echo off
setlocal
cd /d "%~dp0.."
call "%CD%\config.bat"

if exist ".venv\Scripts\python.exe" goto :have_venv

echo [1/3] Tim Python tren may...
set "BASEPY="
where py >nul 2>nul && set "BASEPY=py -3"
if not defined BASEPY (python --version >nul 2>nul && set "BASEPY=python")
if not defined BASEPY if exist "D:\Projects\kickscrew_windows_bridge\.venv\Scripts\python.exe" set "BASEPY=D:\Projects\kickscrew_windows_bridge\.venv\Scripts\python.exe"
if not defined BASEPY (
  echo Khong tim thay Python. Cai Python 3.12 tu https://www.python.org/downloads/ ^(tich "Add python.exe to PATH"^) roi chay lai file nay.
  pause & exit /b 2
)
echo Dung Python: %BASEPY%
if "%BASEPY%"=="py -3" (py -3 -m venv .venv) else ("%BASEPY%" -m venv .venv)
if not exist ".venv\Scripts\python.exe" (echo Tao .venv that bai. Chup man hinh gui lai. & pause & exit /b 2)

:have_venv
echo [2/3] Cai thu vien...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (echo Cai thu vien loi. Chup man hinh gui lai. & pause & exit /b 2)
echo [3/3] Cai trinh duyet Chromium cho Playwright...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 (echo Cai Chromium loi. Chup man hinh gui lai. & pause & exit /b 2)
echo.
echo XONG. Buoc tiep: tools\install_autostart.bat (worker chay ngam, tu bat khi mo may).
pause
