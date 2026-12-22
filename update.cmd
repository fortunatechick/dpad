@echo off
rem Double-click to update DPAD.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*
set "code=%errorlevel%"
echo %* | findstr /i /c:"-Quiet" >nul || pause
exit /b %code%
