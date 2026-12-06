@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Use the ENGLISH keyboard (check ENG at the bottom right of the screen).
set U=admin
set /p U=Username [admin]: 
%PY% oil_server.py --set-password %U%
echo.
pause
