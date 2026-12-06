# OIL STOCK AI: plant server

Reads the three tank levels from the Advantech ADAM-6017-D over Modbus TCP,
converts them to liters, stores history in SQLite, and serves the dashboard
(`../index.html`) in LIVE mode at <http://localhost:8095>.

```
Radar sensors → Red Lion meters → ADAM-6017-D ch0/1/2 (4-20 mA)
             → LAN 192.168.100.40:502 → this PC → http://localhost:8095
```

You only need Python 3.8 or newer. There are no packages to install.

## Run on the plant PC (Windows)

1. Install Python 3 from python.org and tick **Add python.exe to PATH**.
   Check it with `python --version`.
2. Run `test_adam.bat`. It reads the ADAM once and shows raw, liters and
   percent for each tank. Compare these with the Red Lion meters.
3. Run `set_password.bat` once to create a login (e.g. `admin`, at least 8
   characters). You need a login to change tank settings and acknowledge
   events.
4. Run `start_oil_ai.bat`. It starts the server and opens the dashboard.
   Keep the window open; closing it stops the server.

To start the server automatically, put a shortcut to `start_oil_ai.bat` in
`shell:startup`.

## Calibration (`config.json`)

```
liters = (raw - raw_at_zero) × liters_per_count
```

`raw` is the unsigned register value (FC03, unit 1, registers 0/1/2).
The current values were fitted against the meters on 2026-12-06:
`raw_at_zero = 33544.6`, `liters_per_count = 4.7453`. This matches all three
meters within ±1 L. Each tank can have its own values. Restart the server
after you edit `config.json`.

Tank capacity and alert thresholds are set in the dashboard (Settings, login
required). They are stored in the database.

Readings outside −5 % to 105 % of capacity are rejected as a wiring or
range fault, and are not shown as levels.

## Files

| File | What it is |
|---|---|
| `oil_server.py` | the server (Python stdlib only) |
| `config.json` | ADAM address, poll interval, calibration |
| `oil_stock.db` | SQLite history, events, audit, users (created on first run) |

Back up `oil_stock.db` to keep the history.

## Command line

```
python oil_server.py                 # run
python oil_server.py --open          # run and open the browser
python oil_server.py --test-modbus   # read the ADAM once, exit 0/1
python oil_server.py --set-password admin
python oil_server.py --config other.json
```

## Security

- The server listens on 127.0.0.1 only, so only this PC can open the
  dashboard. To allow other PCs, set `"bind": "0.0.0.0"` and list the names
  they use in `"allowed_hosts"`, e.g. `["192.168.100.152:8095"]`. Also open
  the port in Windows Firewall.
- Passwords are stored as PBKDF2-SHA256 hashes. Sessions expire after 12 hours.
- The server only reads from the ADAM. It never writes to it.

## Not done yet

- LINE alerts: the endpoints return 501.
- The Gear Box sight gauge (ลูกดิ่ง) reads about 4,500 L, but the meter reads
  about 13,237 L. Check whether the float is stuck.
