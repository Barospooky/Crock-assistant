# Screen Time – Client Setup & User Guide

## Welcome to Screen Time!

Screen Time helps you understand how you spend your time on your laptop. It automatically tracks active applications and websites, organizes your activity into clear categories, and displays your daily usage through an easy-to-understand dashboard.

You can view your activity on both your **laptop** and **mobile phone**, even when your laptop is switched off (using the latest synced data).

---

## Before You Start

You will need the following items:
- **Screen Time application installer** for your laptop (links below).
- **Cloud Link** – your private dashboard connection URL.
- **Sync Secret** – your private synchronization key.
- **Phone Password** – the password used to access your dashboard on your phone.

Your **Cloud Link**, **Sync Secret**, and **Phone Password** will be shared with you separately.

---

## STEP 1: Download & Install Screen Time

Choose the download that matches your laptop.

### A. For Mac Users (M1 / M2 / M3 / M4)

**[DOWNLOAD SCREEN TIME FOR MAC – DMG](https://drive.google.com/file/d/18VSRcIPLXqvelALASXeVIGyeTWgNmf7v/view?usp=sharing)**

**Installation instructions:**
1. Click the download link above.
2. Download `ScreenTime-Mac-AppleSilicon.dmg`.
3. Open your **Downloads** folder.
4. Double-click the downloaded `.dmg` file.
5. A window containing `ScreenTime.app` will appear.
6. Drag **`ScreenTime.app`** into the **`Applications`** folder.
7. Open your Mac's **Applications** folder.
8. Find **ScreenTime** and **right-click** it.
9. Select **Open → Open** if macOS displays its first-launch security warning.

**Allow Automation Permission**
When macOS asks for permission to access other applications, click **Allow**. This permission helps Screen Time identify browser tabs and categorize websites such as Gmail, WhatsApp Web, Notion, Canva, and Figma.

If you missed the permission prompt:
1. Open **System Settings**.
2. Go to **Privacy & Security**.
3. Select **Automation**.
4. Find **ScreenTime**.
5. Enable the requested access to your browser and **System Events**, if listed.

Your Mac installation is complete!

### B. For Windows Users

**[DOWNLOAD SCREEN TIME FOR WINDOWS – ZIP](https://drive.google.com/file/d/1WKNnw3WvPoB61WjK18KgCBv4b-hcYSG0/view?usp=sharing)**

**Installation instructions:**
1. Click the download link above.
2. Download `ScreenTime-Windows.zip`.
3. Open your **Downloads** folder.
4. Right-click the downloaded ZIP file.
5. Select **Extract All…**.
6. Open the extracted **`ScreenTime`** folder.
7. Find **`ScreenTime.exe`**.
8. Double-click **`ScreenTime.exe`** to launch the application.

If Windows SmartScreen displays a warning:
1. Click **More info**.
2. Select **Run anyway** (only if this is the installer supplied by your trusted Screen Time setup contact).

Your Windows installation is complete!

---

## STEP 2: Configure Cloud Settings

This is a one-time setup that connects your laptop application to your private cloud dashboard. Follow these instructions on your laptop.

### 1. Open Cloud Settings
1. Launch the **Screen Time** application.
2. Find the **`CLOUD SETTINGS`** button in the top section of the application.
3. Click it to open the Cloud Settings window.

### 2. Enter Your Cloud Details
- **A. Cloudflare Worker URL**
  Paste the **Cloud Link** provided by your setup contact. It should look like `https://your-name.workers.dev`. Make sure there are no extra spaces.
- **B. Sync Secret**
  Paste the private **Sync Secret** provided to you. This allows your laptop to securely upload your activity data. Use the **Show** button if you want to check what you entered.
- **C. Sync Every (Minutes)**
  Keep the default value at **`5`**. This means your dashboard will receive updates approximately every five minutes while your laptop application is running.
- **D. Start Silently in Background When I Log In**
  Enable this checkbox so Screen Time starts automatically when you log in to your laptop.

### 3. Test Your Cloud Connection
1. After entering your details, click the **`Test`** button.
2. Wait for the connection check to finish.
3. Look for the success message:
   > `Connected! Worker /health replied OK.`

If you see this message, your cloud connection is working.

### 4. Save Your Settings
1. Click **`Save & Sync`**.
2. Screen Time will save your configuration and start your first synchronization.
3. Check the bottom status bar for:
   > **`● TRACKING LIVE · CLOUD SYNC ON`**

Cloud setup is complete! Your activity will synchronize automatically while the application is running and connected to the internet.

---

## STEP 3: Connect Your Mobile Phone

You can access your Screen Time dashboard directly from your phone.

### 1. Generate Your QR Code
1. Open **Screen Time** on your laptop.
2. Click the **`CONNECT PHONE`** button.
3. A QR code will appear on your screen.

### 2. Open the Dashboard on Your Phone
1. Open your phone's camera and scan the QR code displayed on your laptop.
2. Open the link that appears.
3. Enter the **Phone Password** provided by your setup contact.
4. Tap **`UNLOCK`**.

You should now see your personal Screen Time dashboard. Your phone stays signed in for up to **1 year**, unless browser data is cleared or your access credentials change.

### 3. Add Screen Time to Your Home Screen
For easier access, add the dashboard to your phone's home screen:

- **For iPhone (Safari):** Tap the **Share** icon → **Add to Home Screen** → **Add**.
- **For Android (Chrome):** Tap the **⋮ menu** → **Add to Home screen** or **Install app** → follow the prompts.

> **Note:** Your phone can access the dashboard using **Wi-Fi or mobile data (4G/5G)**. It does not need to be connected to the same Wi-Fi network as your laptop.

---

## STEP 4: Understanding Your Dashboard

Your Screen Time dashboard helps you understand your daily activity at a glance.

- **Today & Yesterday:** Select **`Today`** to view the current day, **`Yesterday`** for the previous day, or use the **`‹` / `›`** arrows and calendar picker to view other available dates.
- **Time by App:** Shows exact desktop app and website names (such as Canva, Figma, WhatsApp Web, Gmail, YouTube, etc.), automatically merged across browsers (Chrome, Edge, Safari, Brave, Arc, Comet, Opera, Vivaldi, and Firefox) with no double counting.
- **Category Donut Chart:** Groups your activity into color-coded categories:
  - **Design** *(violet)*
  - **Video Editing** *(orange)*
  - **Audio & Voice** *(lime green)*
  - **Productivity** *(yellow)*
  - **Communication** *(emerald green)*
  - **Coding & Dev** *(red)*
  - **Research** *(cyan)*
  - **Social Media** *(pink)*
  - **Entertainment** *(bronze)*
  - **System** *(slate gray)*
  - **Other** *(royal blue)*

Hover over a chart slice on your laptop or tap a slice on your phone to see its exact time and percentage.

---

## STEP 5: Everyday Usage

- **When you close the application window (`×`):** Screen Time hides in the system tray (Windows) or menu bar (Mac). Tracking and cloud synchronization continue running in the background.
- **To open the application again:** Click the **Screen Time** icon in your system tray or menu bar and select **Open Screen Time**.
- **To quit the application completely:** Click the **Screen Time** tray or menu bar icon and select **Quit Screen Time**.
- **When your laptop is switched off:** Your phone dashboard remains accessible and displays the latest successfully synchronized information. New activity cannot be collected while your laptop is off; tracking resumes when you turn it on and Screen Time starts again.

---

## STEP 6: Quick Troubleshooting

| Problem | What to do |
|---|---|
| **Cloud connection test fails** | Check your internet connection and verify the Cloud Link starts with `https://` with no extra spaces. |
| **Phone dashboard shows no data** | Wait 1–2 minutes for synchronization, confirm the bottom bar says **`CLOUD SYNC ON`**, and refresh the phone dashboard. |
| **Mac does not identify browser tabs** | Open **System Settings → Privacy & Security → Automation** and allow **ScreenTime** access to **System Events** and your browser. |
| **Phone asks for the password again** | Enter your Phone Password again. This can happen if browser cookies or site data are cleared. |
| **Application does not start automatically** | Open **`CLOUD SETTINGS`**, check **Start silently in background when I log in**, and click **`Save & Sync`**. |
| **Dashboard does not show recent activity** | Make sure your laptop is ON, **Screen Time** is running, and internet access is available. |
| **Want to stop cloud synchronization** | Open **`CLOUD SETTINGS`**, clear both the URL and Sync Secret fields, and click **`Save & Sync`**. Local tracking continues. |

---

## You're All Set!

Your Screen Time application is now ready to use. You can monitor your daily activity from your laptop, access your dashboard from your phone, and review your synchronized history whenever you need it.

Thank you for using **Screen Time**!
