@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where py >/dev/null 2>/dev/null && (set PY=py -3) || (set PY=python)
set /p U=Username (e.g. admin): 
%PY% oil_server.py --set-password %U%
echo.
pause
