@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\chcp.com" 65001 >nul
if not "%~1"=="" goto cli
if not exist "%~dp0scripts\collect_logs_ui.ps1" goto cli
if not exist "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" goto cli
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Sta -ExecutionPolicy Bypass -File "%~dp0scripts\collect_logs_ui.ps1"
exit /b %errorlevel%

:cli
if not exist "%~dp0gui\runtime\python.exe" goto missing
if not exist "%~dp0scripts\collect_logs.py" goto missing
"%~dp0gui\runtime\python.exe" -I -B -X utf8 "%~dp0scripts\collect_logs.py" %*
exit /b %errorlevel%

:missing
echo Please extract the complete BF1BOT AI Patch package before collecting logs.
if not "%~1"=="" exit /b 1
if exist "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -Command "if (-not [Console]::IsInputRedirected -and -not [Console]::IsOutputRedirected) { [void](Read-Host 'Press Enter to close') }"
exit /b 1
