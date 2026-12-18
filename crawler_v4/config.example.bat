@echo off
rem ==== Chep file nay thanh config.bat roi sua 2 dong duoi. Khong chia se config.bat ====
set "SID=DIEN_ID_GOOGLE_SHEET"
set "CRED=C:\duong\dan\service-account.json"
set "PY=%~dp0.venv\Scripts\python.exe"
rem ==== Luu trinh duyet Chromium va cache pip o o D (khong lam day o C) ====
set "PLAYWRIGHT_BROWSERS_PATH=D:\Projects\_shared\ms-playwright"
set "PIP_CACHE_DIR=D:\Projects\_shared\pip-cache"
rem Tieng Viet trong log / console khong bi loi ma hoa
set "PYTHONIOENCODING=utf-8"
