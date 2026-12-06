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
   To start it at boot, put a shortcut to it in `shell:startup`.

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

- The web server listens on 127.0.0.1 only, so only this PC can open the
  dashboard. To allow other PCs, set `"bind": "0.0.0.0"` and list the names
  they use in `"allowed_hosts"`, e.g. `["192.168.100.152:8095"]`. Also open
  the port in Windows Firewall.
- The app uses its own `oil_ai` role, not `postgres`. That role owns only the
  `oil_stock` database.
- The server only reads from the ADAM. It never writes to it.

## Not done yet

- LINE alerts: the endpoints return 501.
- The Gear Box sight gauge (ลูกดิ่ง) reads about 4,500 L, but the meter reads
  about 13,237 L. Check whether the float is stuck.
