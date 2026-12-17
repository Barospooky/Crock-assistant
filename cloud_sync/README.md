# Cloud Sync (Cloudflare Workers + KV)

View your laptop's **Today / Yesterday / Category Donut** screen-time dashboard on your phone from **any network (4G/5G or Wi-Fi)** — even when your laptop is **turned off or asleep**.

- **Cost:** $0/month (Cloudflare free tier: 1 GB storage, 1,000 writes/day, 100,000 reads/day).
- **Isolated:** Does not modify `memory/daily_log.py`, `dashboard/server.py`, or the desktop UI.
- **Privacy-safe:** Uploads **only** screen-time totals, app durations, and categories (no API keys, chats, reminders, or WhatsApp tasks).

## Setup (~5 minutes)

### 1. Deploy the Cloudflare Worker (choose either method)

#### Option A — Using Wrangler CLI (recommended)
```powershell
cd cloud_sync
npx wrangler login
npx wrangler kv namespace create SCREEN_TIME_KV
```
Copy the returned `id` into `cloud_sync/wrangler.toml` replacing `REPLACE_WITH_YOUR_KV_NAMESPACE_ID`.

Then set your two private secrets:
```powershell
npx wrangler secret put SYNC_SECRET     # a long random string (used by your laptop)
npx wrangler secret put VIEW_PASSWORD   # the password you'll type once on your phone
```

Deploy:
```powershell
npx wrangler deploy
```
Copy your deployed URL (looks like `https://crocks-screen-time.<your-name>.workers.dev`).

#### Option B — Cloudflare Web Dashboard
1. Sign up free at https://dash.cloudflare.com.
2. Go to **Storage & Databases → KV → Create a namespace** named `SCREEN_TIME_KV`.
3. Go to **Workers & Pages → Create → Create Worker**, paste the contents of `worker.js`, and deploy.
4. In the Worker's **Settings → Variables & Secrets**:
   - Add **KV Namespace Binding**: variable name `SCREEN_TIME_KV` → select your namespace.
   - Add encrypted **Secrets**: `SYNC_SECRET` and `VIEW_PASSWORD`.

### 2. Enable sync on your laptop

Add these two lines inside `config/api_keys.json` (keep all existing keys intact):
```json
"cloud_sync_url": "https://crocks-screen-time.<your-name>.workers.dev",
"cloud_sync_secret": "<same value as SYNC_SECRET>"
```
Optional: `"cloud_sync_interval_secs": 300` (defaults to 300s = 5 min; unchanged days skip uploads automatically).

Restart the app (`.\.venv\Scripts\python.exe main.py`). On startup it uploads your recent days (up to 30 days) once, then syncs every 5 minutes and once on exit.

### 3. Open on your phone
1. Open your Worker URL in Safari/Chrome on your phone.
2. Enter your `VIEW_PASSWORD` once — your phone stays signed in for **1 year**.
3. Tap **Share / Menu → Add to Home Screen** to use it like a native app.

## Turning it off
Clear `cloud_sync_url` (or remove the keys from `config/api_keys.json`). The sync thread won't start, and everything else continues working unchanged.
