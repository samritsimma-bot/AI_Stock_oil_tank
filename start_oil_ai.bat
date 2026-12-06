@echo off
chcp 65001 >nul
title OIL STOCK AI server
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
set OPEN=--open
:run
%PY% oil_server.py %OPEN%
rem Exit code 0 = stopped on purpose (Ctrl+C). Anything else = crash: start again.
if not errorlevel 1 goto stopped
set OPEN=
echo.
echo Server stopped unexpectedly. Starting again in 10 seconds (close this window to cancel)...
timeout /t 10 /nobreak >nul
goto run
:stopped
echo.
echo Server stopped. Press any key to close.
pause >nul
