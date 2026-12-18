@echo off
setlocal
set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
set "NO_PAUSE=0"
for %%A in (%*) do if /I "%%~A"=="-NonInteractive" set "NO_PAUSE=1"
if not exist "%~dp0scripts\check_update.ps1" goto :missing
"%PS_EXE%" -NoProfile -Sta -ExecutionPolicy Bypass -File "%~dp0scripts\check_update.ps1" %*
set "RC=%ERRORLEVEL%"
goto :done

:missing
echo Missing scripts\check_update.ps1. Extract the complete release ZIP and try again.
set "RC=1"

:done
if "%NO_PAUSE%"=="0" pause
exit /b %RC%
