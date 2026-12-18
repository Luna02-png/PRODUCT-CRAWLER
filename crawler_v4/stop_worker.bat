@echo off
cd /d "%~dp0"
if not exist state mkdir state
echo stop>"state\stop_worker.flag"
echo Da gui lenh tat worker.
echo - Dang cho link: tat trong khoang 10 giay.
echo - Dang quet: luu phan dang quet (STOPPED, du lieu giu nguyen) roi tat. Muon lay not thi dung menu QUET TIEP.
echo Worker se tu bat lai khi khoi dong lai Windows neu da chay tools\install_autostart.bat.
pause
