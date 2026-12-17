# Building Installers (Windows & macOS)

The standalone app (`screentime_app.py`) uses **one codebase** for both **Windows** and **macOS** — without bundling heavy AI/voice/browser dependencies.

## 1. Build both installers automatically (recommended, no Mac needed)

1. Push this repo to **GitHub** (private or public).
2. Open the **Actions** tab on GitHub → select **Build Screen Time Installers (Windows & macOS)** → click **Run workflow** (or push a version tag like `v1.0.0`).
3. Download both finished artifacts:
   - **`ScreenTime-Windows.zip`** → extract and run `ScreenTime/ScreenTime.exe`
   - **`ScreenTime-Mac-AppleSilicon.dmg`** → open and drag **`ScreenTime.app`** into **Applications**

*(For an older Intel Mac, run the macOS job on `macos-15-intel` or build locally on an Intel Mac.)*

## 2. Client first-time setup (zero JSON editing)

1. **Install & open** the app:
   - **Windows:** run `ScreenTime.exe`.
   - **macOS:** drag `ScreenTime.app` to **Applications**. First time only, **right-click `ScreenTime.app` → Open → Open** to allow an unsigned app.
   - *(On macOS, allow Automation permission if prompted so browser tabs like Gmail/WhatsApp Web/Notion are categorized accurately.)*
2. Click **`CLOUD SETTINGS`** in the top bar:
   - Paste the client's **Cloudflare Worker URL** (`https://...workers.dev`)
   - Paste the client's **Sync Secret** (`SYNC_SECRET`)
   - Check **Start silently in background when I log in**
   - Click **Test** → then **Save & Sync**
3. Click **`CONNECT PHONE`** to show the QR code for their phone.
4. On the client's phone: scan the QR code, enter their **`VIEW_PASSWORD`** once, and tap **Add to Home Screen**.

## 3. Where client data is stored

Packaged builds automatically store settings and logs in the OS user data folder (never inside the `.app` bundle):
- **Windows:** `%APPDATA%\ScreenTime\`
- **macOS:** `~/Library/Application Support/ScreenTime/`

Your own `config/api_keys.json`, `memory/daily/`, and `cloud_state/` are **never** included in the installer.

## 4. Per-client Cloudflare Worker (free tier)

For each client, deploy a separate copy of `cloud_sync/worker.js` with:
- Its own KV namespace bound as **`screentime`**
- Its own secrets: **`SYNC_SECRET`** and **`VIEW_PASSWORD`**

This keeps every client's screen-time history isolated and inside Cloudflare's $0/month free tier.

## 5. Run standalone from source (for quick testing)

```powershell
.\.venv\Scripts\python.exe screentime_app.py
```
