# Testing recipe
- Fake Modbus TCP server answering function 03 on a spare port (e.g. 1502); point a scratch copy of config.json at it.
- Local PostgreSQL cluster (`pg_ctlcluster 16 main start` if it stopped - otherwise the page silently falls back to DEMO data).
- Playwright (Chromium): load page, wait ~12 s for data, click nav by Thai label, read `.chart svg text.ax` for axis labels, hover for tooltip, screenshot cards/charts, collect `pageerror`.
- Expose helpers on `window.OilStockAI` (S, TWIN, V8, fc8, fcLine8, today8, ...) - top-level functions are not reachable from Playwright otherwise.
- Kill fake device and server processes when done.
