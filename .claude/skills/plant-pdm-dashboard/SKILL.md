---
name: plant-pdm-dashboard
description: Build or extend a factory "Smart Factory / Predictive Maintenance (PDM)" monitoring dashboard in the style of OIL STOCK AI - sensors read over Modbus TCP (e.g. ADAM-6017), stored in PostgreSQL, served by a small Python stdlib server, shown in a single-file Thai/English index.html with needle gauges, a 3D digital twin, liter-based charts, ML forecasting and PDF/CSV/Excel reports, running on a Windows plant PC with LAN access and auto-restart. Use when starting a new plant/tank/machine monitoring project, adding a page or chart to one, or when the user asks to "ทำแบบ OIL STOCK AI".
---

# Plant PDM dashboard (OIL STOCK AI pattern)

Reference implementation: GitHub `samritsimma-bot/AI_Stock_oil_tank` (`index.html`, `server/oil_server.py`, `*.bat`).
Read it first when it is reachable - copy proven pieces instead of rewriting.

## Talking to the user
- Reply in Thai, short bullet lists. No long explanations unless asked.
- After every change say exactly which file to copy where, and "กด Ctrl+F5".
  If only `index.html` changed, say the server does not need a restart.
- Give the GitHub raw/download link and attach the file when asked "ขอไฟล์ / ขอ link".
- Prefer computer-name URLs (http://PCNAME:port) over raw IPs when sharing LAN links.
- Never overwrite the user's `server/.env` or settings in an update.

## Architecture (keep it boring)
| Layer | Choice |
|---|---|
| Field I/O | Modbus TCP, function 03 holding registers, own socket code (no pymodbus needed). Poll every 5 s, timeout 2 s |
| Scaling | `liters = (raw - raw_at_zero) * liters_per_count` per channel in `server/config.json` |
| Server | Python 3 stdlib `ThreadingHTTPServer`, one file `server/oil_server.py`, serves `index.html` + JSON `/api/*` |
| DB | PostgreSQL via psycopg 3, own schema; hourly rows `readings(ts, <tank>_l..., n)`, plus `settings`, `events`, `users`, `audit` |
| Outage | in-memory/disk outbox when DB is down; flush on reconnect; show "รอบันทึก N แถว" |
| Secrets | `server/.env` (gitignored) loaded with `os.environ.setdefault`; ship `.env.example` |
| Frontend | ONE `index.html`, no build step, inline CSS/JS, SVG charts, WebGL 3D |
| Windows ops | `.bat` files at repo root - see references/windows-ops.md |

API set used: `/api/health` (include modbus host/port, DB state, outbox size), `/api/latest`, `/api/history`,
`/api/events`, `/api/plans`, `/api/audit`, `/api/auth/{login,logout,status}`.
Host-header allowlist; when bound to non-local address add own LAN IPs + hostname automatically.
Swallow `ConnectionError`/`TimeoutError` in `handle_error` (browser closing tabs is not an error).

## UI rules the user expects
Details and snippets: references/ui-patterns.md.
- Default theme "plant": white panels, light grey bg `#f4f5f7`, crimson accent `#c8102e`. Also light / mid / dark / holo themes via `:root[data-theme=..]` tokens.
- Font picker (IBM Plex Sans Thai, Noto Sans Thai, Mitr, system) + size เล็ก/กลาง/ใหญ่/ใหญ่มาก (zoom).
- Header: eyebrow "SMART FACTORY • PREDICTIVE MAINTENANCE", big brand + big "PDM".
- Sidebar shows device IP + ONLINE pill and "Database PostgreSQL ONLINE" pill.
- **Liters first**: big liters number, % small underneath. Every level chart's axis, tooltip and HIGH/LOW/CRIT lines in liters (0 to capacity). Gauges scaled 0 to capacity in liters.
- **Status words** not codes: ปกติ (green) / แจ้งเตือน or ระดับต่ำ (yellow) / ไม่ปกติ or วิกฤต (red). Big status pills.
- Gauge card: arc filled in status colour, thin red/yellow/green scale band outside, card top border + tint follow status. Under it: ใช้ไปวันนี้ (big), เมื่อวาน / เฉลี่ย/วัน (7 วัน) / เดือนนี้, and เติมเข้าวันนี้ only when a refill happened. No per-day mini bar rows (user rejected).
- Usage = sum of level drops from hourly data + live value; rises > 0.5 % of capacity are refills, not usage. Label as estimate, not flow meter.
- 3D twin: labels show name, liters, "% status"; auto-rotate after 15 s idle; no "3D / WEBGL" tech tags, no "ภาพจำลอง" captions, no source chips.
- 3D look (v9.5): sky-gradient backdrop, fog that fades exactly into the backdrop colour, environment reflections on steel/liquid/glass, ACES tone mapping, darker contact shading at tank bases. Snippets: references/3d-realism.md. Next steps the user liked: opaque steel tank + sight glass showing level, walkway lines, spill bund.
- Toolbar simple; extras behind "เพิ่มเติม". Settings / connection pages need a password (shield icon + "ใช้รหัส").
- Forecast chart: solid = measured, **dashed = forecast always**. Before ML is trained draw a trend line (24 h regression, fall back to configured daily use) labelled "พยากรณ์ (แนวโน้ม)".
- ML readiness donuts (pastel): % data collected per tank, "เหลืออีก X%", hours have/need, ETA; after training show Train 60 / Val 20 / Test 20 and accuracy %. Shown on ML page and forecast page.
- Reports: period presets (1 วัน, 7 วัน, เดือน, ปี, กำหนดเอง), Thai dates (วัน เดือน ปี), PDF/CSV/Excel, "ใช้ไปในช่วงนี้ X L" highlighted, daily usage table.

## ML forecasting
- Hourly contiguous history per tank; minimum 120 h before training.
- Candidates: persistence, linear drift, ridge, seasonal naive, random forest, MLP. Pick lowest validation MAE per horizon, report test score.
- Accuracy shown as 100 − MAE (percentage points); band = ±RMSE from validation.
- Runs in the browser (no server ML dependency).

## Workflow for a new project
1. Copy repo skeleton; rename product, tanks/channels, colours, capacities, thresholds in `config.json` and the `TWIN` defaults in `index.html`.
2. Verify Modbus with `test_adam.bat` / `tools/modbus_scan.ps1` before UI work.
3. Run `setup_postgres.bat`, `set_password.bat`, `install.bat`.
4. Test locally with a fake Modbus server + Playwright screenshots (references/testing.md). Check no page errors, axis in liters, status colours.
5. Commit each user request separately; tell the user in Thai which file changed.
