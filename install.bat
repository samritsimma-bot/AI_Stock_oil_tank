@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Installing the PostgreSQL driver (psycopg)...
%PY% -m pip install --upgrade "psycopg[binary]"
echo.
pause
