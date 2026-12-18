' Chay worker NGAM (khong hien cua so den). Bam menu tren Google Sheet la worker tu quet.
' Tat: chay stop_worker.bat. Nhat ky: thu muc logs.
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = dir
sh.Run "cmd /c """ & dir & "\tools\worker_service.bat""", 0, False
