@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Reading ADAM-6017 once...
%PY% oil_server.py --test-modbus
echo.
pause
