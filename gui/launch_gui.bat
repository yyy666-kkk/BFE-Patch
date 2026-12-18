@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\chcp.com" 65001 >nul
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_gui.ps1" %*
set "bf1bot_gui_exit=%errorlevel%"
if not "%bf1bot_gui_exit%"=="0" pause
exit /b %bf1bot_gui_exit%
