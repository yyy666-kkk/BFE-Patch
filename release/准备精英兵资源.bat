@echo off
setlocal
set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "NO_PAUSE=0"
for %%A in (%*) do if /I "%%~A"=="-NonInteractive" set "NO_PAUSE=1"
"%PS_EXE%" -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0scripts\prepare_elite.ps1" %*
set "RC=%ERRORLEVEL%"
if "%NO_PAUSE%"=="0" pause
exit /b %RC%
