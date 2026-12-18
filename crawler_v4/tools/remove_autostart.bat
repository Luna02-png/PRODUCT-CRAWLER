@echo off
cd /d "%~dp0.."
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ProductCrawlerWorker.vbs" 2>nul
echo Da go tu khoi dong. Worker dang chay (neu co) se duoc tat:
call "%CD%\stop_worker.bat"
