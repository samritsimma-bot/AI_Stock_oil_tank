@echo off
chcp 65001 >nul
rem Lets other PCs on the plant LAN open the dashboard at http://<this PC IP>:8095
rem Needs administrator rights once, to open port 8095 in Windows Firewall.
net session >nul 2>&1
if errorlevel 1 goto elevate
cd /d "%~dp0server"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% oil_server.py --lan on
if errorlevel 1 goto end
netsh advfirewall firewall delete rule name="OIL STOCK AI 8095" >nul 2>&1
netsh advfirewall firewall add rule name="OIL STOCK AI 8095" dir=in action=allow protocol=TCP localport=8095 remoteip=localsubnet profile=any >nul
if errorlevel 1 (echo FAILED: could not add the Windows Firewall rule.) else (echo Windows Firewall: port 8095 is open to this LAN only.)
echo.
echo Now close the OIL STOCK AI server window and run start_oil_ai.bat again.
goto end
:elevate
echo Asking for administrator rights to open port 8095 in Windows Firewall...
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
exit /b
:end
echo.
pause
