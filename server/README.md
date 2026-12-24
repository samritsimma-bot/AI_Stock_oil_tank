# OIL STOCK AI: plant server

Reads the three tank levels from the Advantech ADAM-6017-D over Modbus TCP,
converts them to liters, stores them in PostgreSQL, and serves the dashboard
(`../index.html`) in LIVE mode at <http://localhost:8095>.

```
Radar sensors → Red Lion meters → ADAM-6017-D ch0/1/2 (4-20 mA)
             → LAN 192.168.100.40:502 → this PC → PostgreSQL + http://localhost:8095
```

## Install on the plant PC (Windows), once

1. **Python 3**: install from python.org and tick **Add python.exe to PATH**.
2. **PostgreSQL**: install from postgresql.org (Windows installer). Remember the
   `postgres` password you set during the install. Keep the default port 5432.
3. Run **`install.bat`**. It installs the PostgreSQL driver (`psycopg`).
4. Run **`setup_postgres.bat`**. Enter the `postgres` password. It creates:
   - the `oil_ai` login with a random password, saved in `server/.env`
   - the `oil_stock` database (UTF8)
   - the tables in schema `oil_ai`

   It is safe to run again.
5. Run **`test_adam.bat`**. Compare raw, liters and % with the Red Lion meters.
6. Run **`set_password.bat`** to create a dashboard login (e.g. `admin`).
7. Run **`start_oil_ai.bat`**. Keep its window open; closing it stops the server.
   If the server crashes, the window starts it again after 10 s.
8. Run **`install_autostart.bat`** once so the server starts after Windows login.
   PostgreSQL is a Windows service and starts by itself. If the PC must run
   without anyone logging in, set Windows auto-login (`netplwiz`) or ask IT.

## What is stored (schema `oil_ai`)

| Table | Content |
|---|---|
| `readings` | 1 row per minute: average liters of each tank, `n` = samples |
| `events` | level state changes (low / critical / high / normal), acknowledgements |
| `audit` | logins, setting changes, acknowledgements |
| `settings` | tank capacity, thresholds, stock plans |
| `users` | dashboard logins (PBKDF2-SHA256 hashes) |

Times are Unix seconds (`ts`). For reports, Power BI or Grafana use the views
`v_readings`, `v_events` and `v_audit`, which have a real `time` column.

```sql
SELECT time, axle_l, gearbox_l, coolant_l
FROM oil_ai.v_readings
WHERE time > now() - interval '1 day'
ORDER BY time;
```

If PostgreSQL stops, the dashboard keeps showing live levels. Readings stay in
memory (up to about 2 weeks) and are written once PostgreSQL is back. The
header pill shows `PostgreSQL: OFFLINE • N rows waiting` while this happens.

## Calibration (`config.json`)

```
liters = (raw - raw_at_zero) × liters_per_count
```

`raw` is the unsigned register value (FC03, unit 1, registers 0/1/2).
The current values were fitted against the meters on 2026-12-06:
`raw_at_zero = 33544.6`, `liters_per_count = 4.7453`. This matches all three
meters within ±1 L. Each tank can have its own values. Restart the server
after you edit `config.json`.

Readings outside −5 % to 105 % of capacity are rejected as a wiring or
range fault.

## Configuration

`config.json`, section `database`:

```json
{ "type": "postgresql", "host": "127.0.0.1", "port": 5432,
  "dbname": "oil_stock", "user": "oil_ai", "schema": "oil_ai" }
```

The password is not in `config.json`. It is in `server/.env` as
`PGPASSWORD=...`, which `setup_postgres.bat` writes. Never commit `.env`.
To use a PostgreSQL server on another PC, change `host`. That server must
allow this PC in `pg_hba.conf`.

With no PostgreSQL, set `"database": { "type": "sqlite", "path": "oil_stock.db" }`.

## Docker

`docker compose up -d --build` starts the dashboard and its own PostgreSQL 18 (container
`oil-stock-db`, volume `oil_db`). The database is reachable only from the dashboard container.
Settings (copy `.env.example` to `.env` in the repository root):

- `OIL_PORT`: port on this PC (default 8095)
- `OIL_ALLOWED_HOSTS`: every address typed in the browser, with its port, separated by commas.
  Any other address gets "Open the dashboard at http://localhost:8095".

Dashboard login: `docker exec -it oil-stock-ai python server/oil_server.py --set-password admin`

Move the data of an existing PostgreSQL (readings, events, settings, logins) into Docker.
This replaces what is in the Docker database. Stop `start_oil_ai.bat` first, make
`oil_stock.backup` (see Backup), then:

```
docker stop oil-stock-ai
docker exec -i oil-stock-db pg_restore -U oil_ai -d oil_stock --clean --if-exists --no-owner --single-transaction < oil_stock.backup
docker start oil-stock-ai
```

Never run `docker compose down -v`: it deletes the database.

## Command line

```
python oil_server.py                  # run
python oil_server.py --open           # run and open the browser
python oil_server.py --setup-postgres # create role, database, tables
python oil_server.py --test-modbus    # read the ADAM once, exit 0/1
python oil_server.py --set-password admin
python oil_server.py --config other.json
```

## Backup

```
"C:\Program Files\PostgreSQL\16\bin\pg_dump.exe" -U oil_ai -h 127.0.0.1 -F c -f oil_stock.backup oil_stock
```

Use the folder of your installed PostgreSQL version.

## Security

- By default the web server listens on 127.0.0.1 only, so only this PC can
  open the dashboard.
- **Open from other PCs:** run `enable_lan.bat` (it asks for administrator
  rights once), then restart `start_oil_ai.bat`. It writes
  `OIL_HTTP_BIND=0.0.0.0` to `server/.env` (an update does not overwrite it),
  opens TCP 8095 in Windows Firewall for the local subnet only, and prints the
  address to use, e.g. `http://192.168.100.x:8095`. The server accepts this
  PC's own IP addresses and name. For any other name, add it to
  `"allowed_hosts"`, e.g. `["oilpc.plant.local:8095"]`.
  `disable_lan.bat` undoes both.
- Viewing needs no login. Settings need a login. The connection is plain
  HTTP, so use it only on the plant LAN.
- The app uses its own `oil_ai` role, not `postgres`. That role owns only the
  `oil_stock` database.
- The server only reads from the ADAM. It never writes to it.

## Alerts (LINE and e-mail)

Set them up in the dashboard: **ตั้งค่าระบบ** (Settings). You must log in first.
The server sends the alerts itself, so they work with the dashboard closed.

- A tank alerts when its state changes: low, high, critical, or back to normal.
  The change must hold for 6 readings (30 s) first.
- The same tank sends at most 1 low, high or normal alert per 10 minutes on each
  channel. Critical alerts always go out.
- **LINE Messaging API**: up to 5 rows. Each row is a channel access token plus a
  User ID, Group ID or Room ID (`U…`, `C…`, `R…`). If you leave a row's token
  blank, it uses the token of the row above. The recipient must add the Official
  Account as a friend, or invite it to the group. The free plan has a monthly
  message quota.
- **E-mail (SMTP)**: up to 10 recipients.
  - Office 365: `smtp.office365.com`, port 587, STARTTLS. The admin must enable
    SMTP AUTH for the mailbox.
  - Gmail: `smtp.gmail.com`, port 587, STARTTLS, with an App Password.
- Tokens and the SMTP password are stored in the database. They are never sent
  back to the browser.

## Display

- The page always opens in the **ขาว-แดง** (plant: white and crimson) tone. The other
  tones (อ่อน, กลาง, เข้ม, โฮโล) stay one click away.
- **ปรับแต่ง** (Appearance) sets the font (IBM Plex Sans Thai, Sarabun, Prompt, …),
  the text size (เล็ก / กลาง / ใหญ่ / ใหญ่มาก) and the background tint. These are
  saved per browser. Web fonts need internet. Without it, pick
  **Tahoma / Leelawadee**, which is installed on Windows.
- The sidebar shows the ADAM-6017 IP and port from `config.json`, the database,
  and whether each one answers.
- On the 3D page, after 15 s with no click, drag, wheel, touch or key input, the view goes back
  to the overview and rotates. Any input stops the rotation.

## Not done yet

- The Gear Box sight gauge (ลูกดิ่ง) reads about 4,500 L, but the meter reads
  about 13,237 L. Check whether the float is stuck.
