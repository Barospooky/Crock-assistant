# Screen Time — Client Setup & User Guide

Welcome! **Screen Time** quietly tracks how much time you spend in each app and category (Design, Video Editing, Audio & Voice, Productivity, Communication, Coding & Dev, Research, Social Media, Entertainment, System) and lets you view it on your **laptop** or **phone** from anywhere — even when your laptop is closed or turned off.

---

## Before You Start

You should have these **4 items** from your setup contact:
1. The installer for your laptop:
   - **Mac (M1/M2/M3/M4):** [Download `ScreenTime-Mac-AppleSilicon.dmg`](https://drive.google.com/file/d/18VSRcIPLXqvelALASXeVIGyeTWgNmf7v/view?usp=sharing)
   - **Windows:** [Download `ScreenTime-Windows.zip`](https://drive.google.com/file/d/1WKNnw3WvPoB61WjK18KgCBv4b-hcYSG0/view?usp=sharing)
2. **Cloud Link** (looks like `https://your-name.workers.dev`)
3. **Sync Secret** (a private key for your laptop)
4. **Phone Password** (a private password you enter once on your phone)

---

## 1. Install the App

### On macOS (M1 / M2 / M3 / M4)
1. Double-click **`ScreenTime-Mac-AppleSilicon.dmg`**.
2. Drag **`ScreenTime.app`** into the **`Applications`** folder.
3. Open **Applications**, **right-click `ScreenTime.app` → Open → Open**.
   - *(Mac shows an "unidentified developer" message only on the very first launch because it isn't from the App Store. After the first time, it opens normally.)*
4. If macOS asks for **Automation** permission (to read active browser tabs like Gmail, WhatsApp Web, Notion, or Figma), click **OK / Allow**.

> **If you accidentally clicked "Don't Allow":**
> Open **System Settings → Privacy & Security → Automation**, find **ScreenTime**, and turn ON your browser (Chrome / Safari / Edge / etc.).

### On Windows
1. Right-click **`ScreenTime-Windows.zip`** → **Extract All…**
2. Move the extracted **`ScreenTime`** folder somewhere permanent (for example, `Documents\ScreenTime` or `C:\Apps\ScreenTime`).
3. Open the folder and double-click **`ScreenTime.exe`**.
   - *(If Windows Defender SmartScreen appears on first launch, click **More info → Run anyway**.)*

---

## 2. Configure Cloud Settings (One Time — 1 Minute)

1. In the top bar of the **Screen Time** app, click **`CLOUD SETTINGS`**.
2. Fill in:
   - **Cloudflare Worker URL:** paste your **Cloud Link** *(starts with `https://`, no slash at the end needed)*
   - **Sync Secret:** paste your **Sync Secret** *(click **Show** to double-check)*
   - **Sync Every (Minutes):** leave at **`5`** *(recommended)*
3. Check **`Start silently in background when I log in`** so tracking starts automatically whenever you turn on your laptop.
4. Click **`Test`** — wait for the green message:
   > `Connected! Worker /health replied OK.`
5. Click **`Save & Sync`**.
   - The bottom bar will turn green: **`● TRACKING LIVE · CLOUD SYNC ON`**.
   - Your first sync uploads immediately, then updates automatically every 5 minutes (and whenever you close/quit).

---

## 3. Connect Your Phone (One Time — 1 Minute)

1. In the top bar of the **Screen Time** app, click **`CONNECT PHONE`**.
2. A QR code will appear on screen.
3. **Scan the QR code** with your phone camera *(works on Wi-Fi **or** 4G/5G mobile data — no need to be on the same Wi-Fi!)*.
4. Enter your **Phone Password** once and tap **`UNLOCK`**.
   - Your phone stays signed in for **1 year**.
5. *(Recommended)* Pin it like a real app:
   - **iPhone (Safari):** tap **Share** → **Add to Home Screen** → **Add**.
   - **Android (Chrome):** tap **⋮ Menu** → **Add to Home screen** / **Install app**.

---

## 4. Everyday Use

- **Switching dates:** Use **`Today`**, **`Yesterday`**, **`‹` / `›`**, or the **calendar date picker** on either your laptop or phone.
- **Category Donut Chart:** Hover (laptop) or tap (phone) any slice or category row to highlight it and see exact time and percentage in the center.
- **Closing the window (`×`):** Hides the app to the **menu bar (Mac)** or **system tray (Windows)**. Tracking and cloud sync **keep running silently**.
- **Opening it again:** Click the **Screen Time** icon in your menu bar / system tray → **Open Screen Time**.
- **Quitting completely:** Click the tray / menu bar icon → **Quit Screen Time**.
- **Laptop turned off:** Your phone **still opens** and shows everything synced up to the last time the laptop was on!

---

## 5. Quick Troubleshooting

| Issue | Fix |
|---|---|
| **`Test` shows an error in Cloud Settings** | Double-check the URL starts with `https://` and has no extra spaces or typos, and verify you have internet access. |
| **Phone opens but shows no data yet** | Wait 1–2 minutes after clicking **Save & Sync**, then tap **↻ Refresh** on your phone. Make sure the desktop footer says **`CLOUD SYNC ON`**. |
| **Mac tracks `0s` or doesn't separate Gmail / Notion / YouTube tabs** | Check **System Settings → Privacy & Security → Automation** and allow **ScreenTime** to access **System Events** and your browser. |
| **Phone asks for password again** | Happens only if you cleared your phone browser's cookies/site data or the password was changed. Just enter your **Phone Password** again. |
| **App doesn't start after restarting laptop** | Open **`CLOUD SETTINGS`**, confirm **`Start silently in background when I log in`** is checked, and click **`Save & Sync`**. |
| **Want to stop cloud sync** | Open **`CLOUD SETTINGS`**, clear both the URL and Sync Secret fields, and click **`Save & Sync`**. Local tracking continues on your laptop. |
