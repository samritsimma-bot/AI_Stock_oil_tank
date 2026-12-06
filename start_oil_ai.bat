@echo off
chcp 65001 >nul
title OIL STOCK AI server
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% oil_server.py --open
echo.
echo Server stopped. Press any key to close.
pause >nul
