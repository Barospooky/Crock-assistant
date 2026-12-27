/**
 * cloud_sync/worker.js — Cloudflare Worker + KV read-only Screen Time dashboard.
 *
 * Free tier friendly (~3–4 KB/day, 1 GB KV free, 1,000 writes/day free, 100,000 reads/day free).
 * Stores ONLY screen-time JSON under `day:YYYY-MM-DD` (no chats, tasks, reminders, or keys).
 *
 * Required Worker binding:
 *   KV Namespace: screentime
 *
 * Required Worker secrets:
 *   SYNC_SECRET   — Bearer token used ONLY by your laptop's sync_client.py
 *   VIEW_PASSWORD — Password used once on your phone to unlock the dashboard
 */

const COOKIE_NAME = "st_session";
const SESSION_MAX_AGE = 365 * 24 * 3600; // 1 year — log in once on your phone
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const enc = new TextEncoder();

async function sha256Hex(str) {
  const buf = await crypto.subtle.digest("SHA-256", enc.encode(String(str || "")));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function safeEqual(a, b) {
  const ha = await sha256Hex(a);
  const hb = await sha256Hex(b);
  let diff = 0;
  for (let i = 0; i < ha.length; i++) diff |= ha.charCodeAt(i) ^ hb.charCodeAt(i);
  return diff === 0;
}

async function makeSessionCookieValue(env) {
  const exp = Math.floor(Date.now() / 1000) + SESSION_MAX_AGE;
  const sig = await sha256Hex(`v1:${exp}:${env.VIEW_PASSWORD}:${env.SYNC_SECRET || ""}`);
  return `${exp}.${sig}`;
}

function readCookie(req, name) {
  const header = req.headers.get("cookie") || "";
  for (const part of header.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const k = part.slice(0, idx).trim();
    if (k === name) return part.slice(idx + 1).trim();
  }
  return "";
}

async function isAuthenticated(req, env) {
  if (!env.VIEW_PASSWORD) return false;
  const raw = readCookie(req, COOKIE_NAME);
  if (!raw) return false;
  const [expStr, sig] = raw.split(".");
  const exp = Number(expStr);
  if (!exp || !sig || exp < Math.floor(Date.now() / 1000)) return false;
  const expected = await sha256Hex(`v1:${exp}:${env.VIEW_PASSWORD}:${env.SYNC_SECRET || ""}`);
  return safeEqual(sig, expected);
}

function json(obj, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...extraHeaders },
  });
}

function html(body, status = 200) {
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
  });
}

function sanitizePayload(raw) {
  const date = String(raw?.date || "").trim();
  if (!DATE_RE.test(date)) return null;
  const st = raw?.stats || {};
  const apps = Array.isArray(raw?.app_usage) ? raw.app_usage.slice(0, 120) : [];
  const cats = Array.isArray(raw?.category_usage) ? raw.category_usage.slice(0, 20) : [];
  return {
    date,
    synced_at: Number(raw?.synced_at) || Math.floor(Date.now() / 1000),
    stats: {
      laptop_time: String(st.laptop_time || "0s").slice(0, 40),
      laptop_seconds: Number(st.laptop_seconds) || 0,
      top_app: String(st.top_app || "—").slice(0, 120),
    },
    app_usage: apps.map((a) => ({
      app: String(a?.app || "").slice(0, 120),
      category: String(a?.category || "Other").slice(0, 40),
      seconds: Number(a?.seconds) || 0,
      duration: String(a?.duration || "0s").slice(0, 30),
      pct: Number(a?.pct) || 0,
    })),
    category_usage: cats.map((c) => ({
      app: String(c?.app || "Other").slice(0, 40),
      seconds: Number(c?.seconds) || 0,
      duration: String(c?.duration || "0s").slice(0, 30),
      pct: Number(c?.pct) || 0,
    })),
  };
}

function defaultTodayIso() {
  return new Date().toISOString().slice(0, 10);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const path = url.pathname;

    if (path === "/health") {
      return json({ ok: true });
    }

    // 1. Laptop -> Cloudflare upload
    if (path === "/api/sync" && req.method === "POST") {
      if (!env.SYNC_SECRET) return json({ ok: false, error: "SYNC_SECRET not set" }, 500);
      const auth = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
      if (!auth || !(await safeEqual(auth, env.SYNC_SECRET))) {
        return json({ ok: false, error: "Unauthorized" }, 401);
      }
      let raw;
      try {
        raw = await req.json();
      } catch {
        return json({ ok: false, error: "Invalid JSON" }, 400);
      }
      const clean = sanitizePayload(raw);
      if (!clean) return json({ ok: false, error: "Invalid date" }, 400);
      await env.screentime.put(`day:${clean.date}`, JSON.stringify(clean));
      return json({ ok: true, date: clean.date });
    }

    // 2. Phone login -> persistent HttpOnly Secure cookie (1 year)
    if (path === "/api/login" && req.method === "POST") {
      if (!env.VIEW_PASSWORD) return json({ ok: false, error: "VIEW_PASSWORD not set" }, 500);
      let body;
      try {
        body = await req.json();
      } catch {
        return json({ ok: false, error: "Invalid JSON" }, 400);
      }
      const pwd = String(body?.password || "");
      if (!pwd || !(await safeEqual(pwd, env.VIEW_PASSWORD))) {
        return json({ ok: false, error: "Incorrect password" }, 401);
      }
      const val = await makeSessionCookieValue(env);
      return json(
        { ok: true },
        200,
        {
          "Set-Cookie": `${COOKIE_NAME}=${val}; Path=/; Max-Age=${SESSION_MAX_AGE}; HttpOnly; Secure; SameSite=Lax`,
        }
      );
    }

    if (path === "/api/logout" && req.method === "POST") {
      return json(
        { ok: true },
        200,
        { "Set-Cookie": `${COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` }
      );
    }

    // 3. Phone dashboard data
    if (path === "/api/today" && req.method === "GET") {
      if (!(await isAuthenticated(req, env))) {
        return json({ ok: false, error: "Unauthorized" }, 401);
      }
      const requested = String(url.searchParams.get("date") || "").trim();
      const date = DATE_RE.test(requested) ? requested : defaultTodayIso();
      const stored = await env.screentime.get(`day:${date}`, "json");
      if (!stored) {
        return json({
          ok: true,
          date,
          synced_at: null,
          stats: { laptop_time: "0s", laptop_seconds: 0, top_app: "—" },
          app_usage: [],
          category_usage: [],
        });
      }
      return json({ ok: true, ...stored });
    }

    // 4. Phone UI
    if (path === "/" && req.method === "GET") {
      const authed = await isAuthenticated(req, env);
      return html(authed ? DASHBOARD_HTML : LOGIN_HTML);
    }

    return new Response("Not found", { status: 404 });
  },
};

const LOGIN_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>Screen Time</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; background: #00060a; color: #8ffcff; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }
  body { display: flex; align-items: center; justify-content: center; padding: 20px; }
  .card { width: 100%; max-width: 340px; background: #010d14; border: 1px solid #0d3347; border-radius: 14px; padding: 30px 24px; text-align: center; }
  .title { font-size: 18px; font-weight: 700; letter-spacing: 3px; color: #00d4ff; margin-bottom: 6px; }
  .sub { font-size: 11px; color: #3a8a9a; letter-spacing: 1.4px; margin-bottom: 22px; text-transform: uppercase; }
  input {
    width: 100%; padding: 13px 14px; background: #010f18; border: 1px solid #1a5c7a;
    border-radius: 8px; color: #d8f8ff; font-size: 15px; outline: none; text-align: center; margin-bottom: 12px;
  }
  input:focus { border-color: #00d4ff; }
  button {
    width: 100%; padding: 13px; background: #001f2e; border: 1px solid #00d4ff;
    border-radius: 8px; color: #d8f8ff; font-size: 12px; font-weight: 700; letter-spacing: 2px; cursor: pointer;
  }
  button:hover { background: #002d42; }
  .err { min-height: 18px; font-size: 12px; color: #ff5577; margin-top: 10px; }
</style>
</head>
<body>
  <form class="card" onsubmit="return doLogin(event)">
    <div class="title">SCREEN TIME</div>
    <div class="sub">Cloud Dashboard</div>
    <input id="pwd" type="password" placeholder="Enter password" autocomplete="current-password" required autofocus>
    <button type="submit" id="btn">UNLOCK</button>
    <div class="err" id="err"></div>
  </form>
  <script>
    async function doLogin(e) {
      e.preventDefault();
      const btn = document.getElementById('btn');
      const err = document.getElementById('err');
      err.textContent = '';
      btn.disabled = true;
      try {
        const r = await fetch('/api/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ password: document.getElementById('pwd').value }),
        });
        if (r.ok) { location.reload(); return false; }
        const d = await r.json().catch(() => ({}));
        err.textContent = d.error || 'Incorrect password';
      } catch {
        err.textContent = 'Network error';
      }
      btn.disabled = false;
      return false;
    }
  </script>
</body>
</html>`;

const DASHBOARD_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="theme-color" content="#010d14">
<title>Screen Time</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; background: #00060a; color: #8ffcff; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; overflow: hidden; }
  body { display: flex; flex-direction: column; }
  .tm-head {
    flex-shrink: 0; display: flex; flex-direction: column; gap: 8px;
    padding: calc(10px + env(safe-area-inset-top)) 14px 10px;
    border-bottom: 1px solid #0d3347; background: #010d14;
  }
  .tm-head-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .tm-head-right { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
  .tm-title-col { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
  .tm-title { font-size: 16px; font-weight: 700; letter-spacing: 2px; color: #00d4ff; line-height: 1.1; }
  .tm-date-sub { font-size: 10px; letter-spacing: 0.5px; color: #3a8a9a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tm-nav { display: flex; align-items: center; gap: 5px; width: 100%; }
  .tm-btn {
    background: transparent; border: 1px solid #1a5c7a; color: #00d4ff;
    height: 30px; padding: 0 9px; border-radius: 5px; font-size: 11px; font-weight: 700;
    cursor: pointer; white-space: nowrap; flex-shrink: 0;
  }
  .tm-btn:hover { background: #001f2e; border-color: #00d4ff; }
  .tm-btn.active { background: #001f2e; color: #d8f8ff; border-color: #00d4ff; }
  .tm-btn.icon { width: 30px; padding: 0; font-size: 15px; line-height: 1; }
  .tm-btn:disabled { color: #3a8a9a; border-color: #0d3347; cursor: not-allowed; background: transparent; }
  .tm-date-input {
    flex: 1 1 auto; min-width: 0; height: 30px; background: #010f18; color: #d8f8ff;
    border: 1px solid #1a5c7a; border-radius: 5px; padding: 0 6px;
    font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 11px; color-scheme: dark; outline: none;
  }
  .tm-conn {
    display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 8px;
    border-radius: 99px; font-size: 9px; font-weight: 700; letter-spacing: 0.9px;
    border: 1px solid rgba(0,255,136,0.4); background: rgba(0,255,136,0.08); color: #00ff88; text-transform: uppercase;
    white-space: nowrap;
  }
  .tm-conn-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
  @media (min-width: 780px) {
    .tm-head { flex-direction: row; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 18px; }
    .tm-head-top { flex: 1; }
    .tm-nav { width: auto; flex-shrink: 0; }
    .tm-date-input { flex: 0 0 132px; }
  }
  .tm-body {
    flex: 1 1 0%; min-height: 0; overflow-y: auto; overflow-x: hidden;
    -webkit-overflow-scrolling: touch; display: block;
    padding: 12px 12px calc(30px + env(safe-area-inset-bottom));
  }
  .tm-inner { max-width: 1060px; margin: 0 auto; }
  .tm-kpis { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
  @media (max-width: 560px) {
    .tm-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .tm-kpi-top { grid-column: 1 / -1; }
  }
  .tm-kpi { background: #010f18; border: 1px solid #0d3347; border-radius: 8px; padding: 10px 12px; min-width: 0; }
  .tm-kpi-lbl { font-size: 9px; font-weight: 700; letter-spacing: 1.4px; color: #3a8a9a; }
  .tm-kpi-val { font-size: 19px; font-weight: 700; margin-top: 2px; color: #00d4ff; font-family: 'Cascadia Mono', 'Consolas', monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tm-kpi-val.white { color: #d8f8ff; font-size: 16px; }
  .tm-kpi-val.green { color: #00ff88; }
  .tm-kpi-sub { font-size: 11px; color: #5ab8cc; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tm-grid { display: grid; grid-template-columns: minmax(0, 6fr) minmax(0, 5fr); gap: 10px; align-items: start; margin-bottom: 10px; }
  @media (max-width: 780px) {
    .tm-grid { grid-template-columns: minmax(0, 1fr); }
    .tm-card-cat { order: -1; }
  }
  .tm-card { background: #010d14; border: 1px solid #0d3347; border-radius: 8px; padding: 12px 13px; display: block; min-width: 0; overflow: visible; }
  .tm-card-hdr { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding-bottom: 8px; margin-bottom: 10px; border-bottom: 1px solid #0d3347; }
  .tm-sec-title { font-size: 10px; font-weight: 700; letter-spacing: 1.5px; color: #00d4ff; text-transform: uppercase; }
  .tm-sec-meta { font-size: 10px; color: #3a8a9a; font-family: 'Cascadia Mono', 'Consolas', monospace; white-space: nowrap; }
  .tm-bars { display: flex; flex-direction: column; gap: 11px; }
  .tm-bar-row { display: grid; grid-template-columns: minmax(90px, 145px) minmax(0, 1fr) auto; align-items: center; gap: 10px; font-size: 12px; min-width: 0; }
  @media (max-width: 600px) {
    .tm-bar-row { grid-template-columns: minmax(0, 1fr) auto; gap: 5px 8px; }
    .tm-bar-track { grid-column: 1 / -1; grid-row: 2; width: 100%; height: 9px; }
    .tm-bar-val { min-width: 0; font-size: 11px; }
  }
  .tm-bar-name { color: #8ffcff; font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .tm-bar-track { height: 12px; background: #010f18; border: 1px solid #0d3347; border-radius: 99px; overflow: hidden; padding: 1px; }
  .tm-bar-fill { height: 100%; border-radius: 99px; transition: width 0.25s ease; }
  .tm-bar-val { font-size: 11px; color: #5ab8cc; white-space: nowrap; text-align: right; font-family: 'Cascadia Mono', 'Consolas', monospace; min-width: 96px; }
  .tm-donut-wrap { display: flex; align-items: center; justify-content: center; padding: 6px 0 10px; }
  .tm-donut-svg { width: 196px; height: 196px; max-width: 100%; display: block; overflow: visible; }
  .tm-donut-slice { cursor: pointer; transition: opacity 0.16s ease, stroke-width 0.16s ease; }
  .tm-legend { display: flex; flex-direction: column; gap: 3px; }
  .tm-legend-row { display: grid; grid-template-columns: 10px minmax(0, 1fr) auto 46px; align-items: center; gap: 8px; padding: 7px 8px; border-radius: 5px; border: 1px solid transparent; cursor: pointer; }
  .tm-legend-row.hot { background: #001f2e; border-color: #1a5c7a; }
  .tm-legend-dot { width: 9px; height: 9px; border-radius: 50%; }
  .tm-legend-name { font-size: 12px; font-weight: 600; color: #8ffcff; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tm-legend-dur { font-size: 11px; font-weight: 700; color: #d8f8ff; font-family: 'Cascadia Mono', 'Consolas', monospace; }
  .tm-legend-pct { font-size: 11px; color: #3a8a9a; text-align: right; font-family: 'Cascadia Mono', 'Consolas', monospace; }
  .tm-foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; font-size: 11px; color: #3a8a9a; padding: 4px 2px 6px; line-height: 1.4; }
  .tm-live { font-size: 10px; font-weight: 700; letter-spacing: 1px; color: #00ff88; white-space: nowrap; }
  .tm-live.archive { color: #3a8a9a; }
  .tm-empty { color: #3a8a9a; font-size: 12px; text-align: center; padding: 20px 10px; line-height: 1.5; }
  .tm-item { background: #010f18; border: 1px solid #0d3347; border-radius: 6px; padding: 10px 12px; font-size: 13px; color: #8ffcff; }
</style>
</head>
<body>
  <div class="tm-head">
    <div class="tm-head-top">
      <div class="tm-title-col">
        <div class="tm-title" id="tm-title">TODAY</div>
        <div class="tm-date-sub" id="tm-date-sub">Loading…</div>
      </div>
      <div class="tm-head-right">
        <span class="tm-conn"><span class="tm-conn-dot"></span><span>CLOUD</span></span>
        <button class="tm-btn icon" onclick="loadToday()" title="Refresh">↻</button>
      </div>
    </div>
    <div class="tm-nav">
      <button class="tm-btn active" id="tm-today-btn" onclick="setTodayDate('today')">Today</button>
      <button class="tm-btn" id="tm-yest-btn" onclick="setTodayDate('yesterday')">Yesterday</button>
      <button class="tm-btn icon" id="tm-prev" onclick="shiftToday(-1)" title="Previous day">‹</button>
      <input class="tm-date-input" id="tm-date-pick" type="date" onchange="onTodayDatePick(this.value)" title="Pick a date">
      <button class="tm-btn icon" id="tm-next" onclick="shiftToday(1)" title="Next day" disabled>›</button>
    </div>
  </div>
  <div class="tm-body" id="tm-body">
    <div class="tm-inner"><div class="tm-item">Loading…</div></div>
  </div>

<script>
const _CAT_COLORS = {
  'Design': '#9b59ff',         // Vivid violet
  'Video Editing': '#ff7b29',  // Tangerine orange
  'Audio & Voice': '#a3e635',  // Electric lime
  'Productivity': '#ffd43b',   // Bright yellow
  'Communication': '#00e676',  // Emerald green
  'Coding & Dev': '#ff3b3b',   // Vivid red
  'Research': '#00d4ff',       // Bright cyan
  'Social Media': '#ff57b9',   // Hot pink
  'Entertainment': '#c98a4b',  // Warm bronze
  'System': '#7c8ea6',         // Cool slate gray
  'Other': '#4f7dff',          // Royal blue
};
const _FALLBACK = ['#9b59ff', '#ff7b29', '#a3e635', '#ffd43b', '#00e676', '#ff3b3b', '#00d4ff', '#ff57b9', '#c98a4b', '#7c8ea6', '#4f7dff'];
const _catColor = (name, idx) => _CAT_COLORS[name] || _FALLBACK[idx % _FALLBACK.length];
const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');

function _localTodayIso() {
  const d = new Date();
  return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
}
function _isoAddDays(iso, delta) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
}
function _niceDate(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return {
    full: dt.toLocaleDateString('en-GB', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' }),
    day: dt.toLocaleDateString('en-GB', { weekday: 'long', timeZone: 'UTC' }).toUpperCase(),
  };
}
function _ago(tsSec) {
  if (!tsSec) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
  if (diff < 60) return 'synced just now';
  const m = Math.floor(diff / 60);
  if (m < 60) return 'synced ' + m + 'm ago';
  const h = Math.floor(m / 60);
  if (h < 24) return 'synced ' + h + 'h ago';
  return 'synced ' + Math.floor(h / 24) + 'd ago';
}

let _todayDate = _localTodayIso();
let _cats = [], _colors = [], _totalLbl = '0s', _hoverIdx = -1;

function setTodayDate(which) {
  const today = _localTodayIso();
  _todayDate = which === 'yesterday' ? _isoAddDays(today, -1) : today;
  loadToday();
}
function onTodayDatePick(val) {
  if (!val) return;
  const today = _localTodayIso();
  _todayDate = val > today ? today : val;
  loadToday();
}
function shiftToday(delta) {
  const today = _localTodayIso();
  const nxt = _isoAddDays(_todayDate, delta);
  if (nxt > today) return;
  _todayDate = nxt;
  loadToday();
}

function _buildDonut(cats, colors, totalLbl) {
  const size = 196, cx = 98, cy = 98, r = 72, stroke = 19, circ = 2 * Math.PI * r;
  let h = '<svg class="tm-donut-svg" viewBox="0 0 ' + size + ' ' + size + '">';
  h += '<circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="#010f18" stroke-width="' + stroke + '"/>';
  h += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (r + stroke / 2) + '" fill="none" stroke="#0d3347" stroke-width="1"/>';
  h += '<circle cx="' + cx + '" cy="' + cy + '" r="' + (r - stroke / 2) + '" fill="none" stroke="#0d3347" stroke-width="1"/>';
  const vals = cats.map(c => Math.max(0, Number(c.seconds || c.pct || 0)));
  const total = vals.reduce((a, b) => a + b, 0);
  const nz = vals.filter(v => v > 0).length;
  const gap = nz > 1 ? 3.5 : 0;
  let off = 0;
  if (total > 0) {
    cats.forEach((c, i) => {
      const v = vals[i];
      if (v <= 0) return;
      const raw = (v / total) * circ;
      const seg = nz > 1 ? Math.max(2, raw - gap) : raw;
      h += '<circle class="tm-donut-slice" data-idx="' + i + '" cx="' + cx + '" cy="' + cy + '" r="' + r + '" '
        + 'fill="none" stroke="' + colors[i] + '" stroke-width="' + stroke + '" '
        + 'stroke-dasharray="' + seg.toFixed(2) + ' ' + (circ - seg).toFixed(2) + '" '
        + 'stroke-dashoffset="' + (-(off + gap / 2)).toFixed(2) + '" '
        + 'transform="rotate(-90 ' + cx + ' ' + cy + ')" '
        + 'onmouseenter="setDonutHover(' + i + ')" onmouseleave="setDonutHover(-1)" '
        + 'onclick="setDonutHover(_hoverIdx === ' + i + ' ? -1 : ' + i + ')"/>';
      off += raw;
    });
  }
  h += '<text id="dt" x="' + cx + '" y="' + (cy - 19) + '" text-anchor="middle" fill="#3a8a9a" font-size="10" font-weight="700" letter-spacing="1.4">' + (cats.length ? 'TOTAL' : '') + '</text>';
  h += '<text id="dm" x="' + cx + '" y="' + (cy + 5) + '" text-anchor="middle" fill="' + (cats.length ? '#d8f8ff' : '#3a8a9a') + '" font-size="19" font-weight="700" font-family="Cascadia Mono, Consolas, monospace">' + (cats.length ? esc(totalLbl) : '—') + '</text>';
  h += '<text id="db" x="' + cx + '" y="' + (cy + 24) + '" text-anchor="middle" fill="#5ab8cc" font-size="11">' + (cats.length ? (cats.length === 1 ? '1 category' : cats.length + ' categories') : 'No data') + '</text>';
  return h + '</svg>';
}

function setDonutHover(idx) {
  _hoverIdx = idx;
  document.querySelectorAll('.tm-donut-slice').forEach(el => {
    const i = Number(el.getAttribute('data-idx'));
    if (idx < 0) { el.style.opacity = '1'; el.setAttribute('stroke-width', '19'); }
    else if (i === idx) { el.style.opacity = '1'; el.setAttribute('stroke-width', '25'); }
    else { el.style.opacity = '0.3'; el.setAttribute('stroke-width', '19'); }
  });
  document.querySelectorAll('.tm-legend-row').forEach(el => {
    el.classList.toggle('hot', Number(el.getAttribute('data-idx')) === idx);
  });
  const dt = document.getElementById('dt'), dm = document.getElementById('dm'), db = document.getElementById('db');
  if (!dt || !dm || !db) return;
  if (idx >= 0 && _cats[idx]) {
    dt.textContent = String(_cats[idx].app || '').toUpperCase();
    dt.setAttribute('fill', _colors[idx]);
    dm.textContent = _cats[idx].duration || '0s';
    db.textContent = _cats[idx].pct + '%';
  } else if (_cats.length) {
    dt.textContent = 'TOTAL';
    dt.setAttribute('fill', '#3a8a9a');
    dm.textContent = _totalLbl;
    db.textContent = _cats.length === 1 ? '1 category' : _cats.length + ' categories';
  } else {
    dt.textContent = ''; dm.textContent = '—'; db.textContent = 'No data';
  }
}

async function loadToday() {
  const body = document.getElementById('tm-body');
  const today = _localTodayIso();
  const yesterday = _isoAddDays(today, -1);
  if (_todayDate > today) _todayDate = today;
  const isToday = _todayDate === today;
  const isYesterday = _todayDate === yesterday;
  const nd = _niceDate(_todayDate);

  document.getElementById('tm-title').textContent = isToday ? 'TODAY' : (isYesterday ? 'YESTERDAY' : nd.day);
  document.getElementById('tm-date-sub').textContent = nd.full + ' · ' + _todayDate;
  document.getElementById('tm-today-btn').classList.toggle('active', isToday);
  document.getElementById('tm-yest-btn').classList.toggle('active', isYesterday);
  document.getElementById('tm-next').disabled = isToday;
  const pick = document.getElementById('tm-date-pick');
  pick.max = today; pick.value = _todayDate;

  try {
    const r = await fetch('/api/today?date=' + encodeURIComponent(_todayDate));
    if (r.status === 401) { location.reload(); return; }
    const d = await r.json();
    const st = d.stats || {};
    const apps = d.app_usage || [];
    const cats = d.category_usage || [];
    const totalTime = st.laptop_time || '0s';
    const top = apps[0] || null;
    _cats = cats; _colors = cats.map((c, i) => _catColor(c.app, i)); _totalLbl = totalTime; _hoverIdx = -1;

    let html = '<div class="tm-inner">'
      + '<div class="tm-kpis">'
      + '<div class="tm-kpi"><div class="tm-kpi-lbl">TOTAL TIME</div><div class="tm-kpi-val">' + esc(totalTime) + '</div><div class="tm-kpi-sub">' + (isToday ? 'today so far' : 'on ' + esc(_todayDate)) + '</div></div>'
      + '<div class="tm-kpi"><div class="tm-kpi-lbl">APPS &amp; SITES</div><div class="tm-kpi-val green">' + apps.length + '</div><div class="tm-kpi-sub">' + (cats.length === 1 ? '1 category' : cats.length + ' categories') + '</div></div>'
      + '<div class="tm-kpi tm-kpi-top"><div class="tm-kpi-lbl">TOP APP</div><div class="tm-kpi-val white" title="' + esc(top ? top.app : '') + '">' + esc(top ? top.app : '—') + '</div><div class="tm-kpi-sub">' + (top ? esc(top.duration) + ' · ' + esc(top.pct) + '% of total' : 'no activity recorded') + '</div></div>'
      + '</div><div class="tm-grid">'
      + '<div class="tm-card"><div class="tm-card-hdr"><div class="tm-sec-title">Time by app</div><div class="tm-sec-meta">' + (apps.length ? apps.length + ' tracked' : '') + '</div></div><div class="tm-bars">';

    if (!apps.length) {
      html += '<div class="tm-empty">' + (isToday ? 'No data synced yet today.' : 'No app time recorded on ' + esc(_todayDate) + '.') + '</div>';
    } else {
      apps.forEach((a, i) => {
        const col = _catColor(a.category || '', i);
        const pct = Math.max(1, Math.min(100, Math.round(Number(a.pct) || 0)));
        html += '<div class="tm-bar-row"><div class="tm-bar-name">' + esc(a.app) + '</div>'
          + '<div class="tm-bar-track"><div class="tm-bar-fill" style="width:' + pct + '%;background:' + col + '"></div></div>'
          + '<div class="tm-bar-val">' + esc(a.duration) + ' (' + esc(a.pct) + '%)</div></div>';
      });
    }

    html += '</div></div><div class="tm-card tm-card-cat"><div class="tm-card-hdr"><div class="tm-sec-title">Time by category</div><div class="tm-sec-meta">' + (cats.length ? cats.length + ' groups' : '') + '</div></div>'
      + '<div class="tm-donut-wrap">' + _buildDonut(cats, _colors, totalTime) + '</div><div class="tm-legend">';

    if (!cats.length) {
      html += '<div class="tm-empty">No category data.</div>';
    } else {
      cats.forEach((c, i) => {
        html += '<div class="tm-legend-row" data-idx="' + i + '" onmouseenter="setDonutHover(' + i + ')" onmouseleave="setDonutHover(-1)" onclick="setDonutHover(_hoverIdx === ' + i + ' ? -1 : ' + i + ')">'
          + '<span class="tm-legend-dot" style="background:' + _colors[i] + '"></span>'
          + '<span class="tm-legend-name">' + esc(c.app) + '</span>'
          + '<span class="tm-legend-dur">' + esc(c.duration) + '</span>'
          + '<span class="tm-legend-pct">' + esc(c.pct) + '%</span></div>';
      });
    }

    const syncText = d.synced_at ? _ago(d.synced_at) : (isToday ? 'waiting for laptop sync' : 'ARCHIVE');
    html += '</div></div></div>'
      + '<div class="tm-foot"><span>Foreground app time (includes idle). Categories are estimated.</span>'
      + '<span class="tm-live ' + (d.synced_at ? '' : 'archive') + '">' + esc(syncText) + '</span></div></div>';

    body.innerHTML = html;
  } catch (e) {
    body.innerHTML = '<div class="tm-inner"><div class="tm-item">Could not load: ' + esc(e.message || e) + '</div></div>';
  }
}

loadToday();
setInterval(() => {
  if (document.visibilityState === 'visible' && _todayDate === _localTodayIso()) loadToday();
}, 60000);
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && _todayDate === _localTodayIso()) loadToday();
});
</script>
</body>
</html>`;
