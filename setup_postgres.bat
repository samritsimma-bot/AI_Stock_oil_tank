@echo off
chcp 65001 >nul
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
echo Creates the oil_ai login, the oil_stock database and the tables.
echo You need the postgres password you chose when installing PostgreSQL.
echo.
%PY% oil_server.py --setup-postgres
echo.
pause
