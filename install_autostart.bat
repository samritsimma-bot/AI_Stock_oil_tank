@echo off
chcp 65001 >nul
rem Puts a shortcut to start_oil_ai.bat in the Windows Startup folder (runs after login, minimized).
set "TARGET=%~dp0start_oil_ai.bat"
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\OIL STOCK AI.lnk"
if not exist "%TARGET%" goto missing
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); $s.TargetPath=$env:TARGET; $s.WorkingDirectory=(Split-Path $env:TARGET); $s.WindowStyle=7; $s.Save()"
if exist "%LNK%" goto ok
echo FAILED: could not create the startup shortcut.
goto end
:missing
echo FAILED: put this file in the same folder as start_oil_ai.bat
goto end
:ok
echo OK: OIL STOCK AI will start by itself after Windows login.
echo To undo: Win+R, type shell:startup, delete "OIL STOCK AI".
:end
echo.
pause
