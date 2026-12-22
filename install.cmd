@echo off
rem Double-click to set up or repair DPAD. The execution policy is lifted for this one process only.
if not exist "%~dp0install.ps1" goto unzip
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "code=%errorlevel%"
echo %* | findstr /i /c:"-Quiet" >nul || pause
exit /b %code%
:unzip
echo PROBLEM: DPAD is still inside the ZIP file.
echo WHAT TO DO: Right-click the ZIP, choose "Extract All", then run install.cmd from the new folder.
pause
exit /b 1
