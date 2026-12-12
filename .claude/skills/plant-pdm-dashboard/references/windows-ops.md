# Windows plant-PC operations

- `start_oil_ai.bat`: loop - run `python server\oil_server.py --open` (open browser first time only); non-zero exit → `timeout /t 10` and restart; exit 0 → "Server stopped".
- `install_autostart.bat`: shortcut to start_oil_ai.bat in `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`, minimized. Auto-login via `netplwiz` if the PC must survive reboots unattended.
- `enable_lan.bat` (self-elevates with `net session` / PowerShell RunAs):
  `oil_server.py --lan on` writes `OIL_HTTP_BIND=0.0.0.0` into `server\.env` (not config.json, so ZIP updates keep it) and
  `netsh advfirewall firewall add rule name="OIL STOCK AI 8095" dir=in action=allow protocol=TCP localport=8095 remoteip=localsubnet profile=any`.
  `disable_lan.bat` reverses both. Run once; survives reboots.
- `setup_postgres.bat`, `set_password.bat`, `install.bat`, `test_adam.bat`, `tools\modbus_scan.ps1`.
- `.bat` files must use CRLF line endings and `chcp 65001` for Thai text.
- Updates: user downloads ZIP from GitHub and copies over the install folder; tell them which files changed and to keep `server\.env`.
