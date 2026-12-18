@echo off
setlocal
set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS_EXE%" set "PS_EXE=powershell"
set "NO_PAUSE=0"
for %%A in (%*) do (
    if /I "%%~A"=="-NonInteractive" set "NO_PAUSE=1"
)
if not exist "%~dp0scripts\uninstall.ps1" goto :missing_files
"%PS_EXE%" -NoProfile -Sta -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall.ps1" %*
set "RC=%ERRORLEVEL%"
goto :done

:missing_files
"%PS_EXE%" -NoProfile -Command "if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = [Text.Encoding]::UTF8 }; Write-Host ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('W+mUmeivr10g57y65bCR6KGl5LiB5YyF5paH5Lu277yB6K+35YWI5bCG5pW05Liq5Y6L57yp5YyF5a6M5YWo6Kej5Y6L5Yiw5paH5Lu25aS55Lit77yM5LiN6KaB5Zyo5Y6L57yp5YyF6aKE6KeI56qX5Y+j6YeM55u05o6l5Y+M5Ye76L+Q6KGM77yB'))) -ForegroundColor Red"
set "RC=1"

:done
if "%NO_PAUSE%"=="0" (
    echo.
    pause
)
exit /b %RC%
