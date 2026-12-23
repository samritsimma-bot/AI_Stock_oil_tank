---
name: plant-html-dashboard
description: Build or restyle ONLY the front-end HTML of a factory monitoring dashboard in the OIL STOCK AI style - one self-contained index.html (no build step, no framework) with plant white/crimson theme, liter-first needle gauges in red/yellow/green, usage today/yesterday/avg/month, SVG charts in real units with dashed forecast lines, ML-readiness donut rings, a WebGL 3D digital twin with realistic shading, Thai/English text and PDF/CSV/Excel export. Use when the user wants just the HTML page ("เฉพาะ HTML"), a static prototype, or to re-skin an existing dashboard; backend, database and Windows setup are out of scope.
---

# Plant HTML dashboard (front-end only)

Output is ONE file `index.html`: inline CSS + JS, no npm, no CDN required, opens by double-click.
Reference: `index.html` in GitHub `samritsimma-bot/AI_Stock_oil_tank` - copy proven pieces.

## Talking to the user
- Thai, short bullet lists. After each change: "เอาไฟล์ index.html ไปวางทับ แล้วกด Ctrl+F5".
- Attach the file and give the GitHub raw link when asked.

## Data hook (keep the page backend-agnostic)
```js
// Replace only this function to connect any source (REST, CSV, WebSocket).
async function loadData(){
  try{const r=await fetch('/api/latest',{cache:'no-store'});if(r.ok)return {mode:'LIVE',...await r.json()}}catch{}
  return demoData();            // clearly labelled DEMO / SIMULATION
}
```
- Always show data source and status: LIVE / DEMO / STALE / ไม่มีข้อมูล. Never invent history or accuracy.
- Keep values in one state object (`TWIN.levels`, `TWIN.caps`, thresholds), render pages from it.

## Layout
- Sidebar groups: ติดตาม (ภาพรวม, 3D Digital Twin, ระดับ & เซนเซอร์, แจ้งเตือน) / ปัญญาประดิษฐ์ (AI พยากรณ์, Machine Learning, วางแผนสต็อก, วิเคราะห์ข้อมูล) / ปฏิบัติการ (รายงาน PDF / CSV, ตั้งค่าระบบ).
- Sidebar bottom: device IP + ONLINE pill, Database ONLINE pill, version.
- Header: red eyebrow "SMART FACTORY • PREDICTIVE MAINTENANCE", page title, connection pill, clock (BKK, Buddhist year), theme buttons, ไทย/EN.
- Simple toolbar; rarely used options behind "เพิ่มเติม ▾". Settings pages behind a password.
- Hash routing (`#overview`, `#twin`, ...), remember last page in localStorage (wrapped in try/catch).

## Design system
- Themes via `:root[data-theme=...]` tokens: plant (default: bg `#f4f5f7`, panel `#fff`, accent `#c8102e`), light, mid, dark, holo.
- Font picker: IBM Plex Sans Thai, Noto Sans Thai, Mitr, system; size เล็ก/กลาง/ใหญ่/ใหญ่มาก via root zoom.
- Status colours: ปกติ green, แจ้งเตือน/ระดับต่ำ/ระดับสูง gold, วิกฤต red, ไม่มีข้อมูล grey. Big pills (14 px).
- Cards: 14 px radius, soft shadow, status-coloured top border + light tint. Selected card outline neutral, never red.
- Numbers tabular, liters big / % small. Units always shown.

## Components (snippets in references/ui-patterns.md)
1. **Gauge card** - SVG arc 0 → capacity in liters, fill in status colour, thin red/yellow/green scale band, needle; below: ใช้ไปวันนี้ (big), เมื่อวาน / เฉลี่ย/วัน (7 วัน) / เดือนนี้, เติมเข้าวันนี้ only if refilled. No mini bar rows.
2. **Charts** - own SVG line chart with hover tooltip; tag series with `tank:i` and convert % → liters in one wrapper; solid = measured, dashed = forecast, shaded forecast zone with "คาดการณ์ →" divider; HIGH/LOW/CRIT lines.
3. **Forecast** - ML model when trained, else trend line labelled "พยากรณ์ (แนวโน้ม)"; never a rising forecast without a refill.
4. **ML rings** - donut per tank: % data ready, "เหลืออีก X%", hours have/need; after training Train/Val/Test + accuracy.
5. **3D twin** - WebGL2, tanks with liquid at measured level, ladders, pumps, labels (name, liters, % status), idle auto-rotate 15 s, zoom/reset/fullscreen, transparent/cutaway toggle. Realism recipe: references/3d-realism.md. Fallback message if WebGL is unavailable.
6. **Reports** - period presets, Thai dates, "ใช้ไปในช่วงนี้ X L", export PDF (canvas → JPEG pages), CSV (UTF-8 BOM), XLSX (hand-built zip) - no libraries.

## Do not
- No "3D / WEBGL" tech tags, no "ภาพจำลอง" captions, no unused chips.
- No external fonts/scripts required for the page to work offline (Google Fonts optional with fallback).
- Don't show % where liters are expected.

## Check before delivering
- Playwright: open each page, no `pageerror`, chart axis shows liters, gauges coloured by status, 3D canvas renders (swiftshader flags), screenshots of light + dark.
- Narrow width (≤ 900 px) still readable.
