@echo off
setlocal EnableExtensions DisableDelayedExpansion
if exist "%~dp0gui\launch_gui.bat" goto launch
echo Please extract the complete BF1BOT AI Patch package before running this file.
pause
exit /b 1
:launch
"%~dp0gui\launch_gui.bat" --launch-game %*
