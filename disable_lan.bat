@echo off
chcp 65001 >nul
rem Back to this PC only (http://localhost:8095) and closes port 8095 in Windows Firewall.
net session >nul 2>&1
if errorlevel 1 goto elevate
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% oil_server.py --lan off
netsh advfirewall firewall delete rule name="OIL STOCK AI 8095" >nul 2>&1
echo Windows Firewall: rule "OIL STOCK AI 8095" removed.
echo.
echo Now close the OIL STOCK AI server window and run start_oil_ai.bat again.
goto end
:elevate
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
exit /b
:end
echo.
pause
