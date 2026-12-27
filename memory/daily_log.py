"""memory/daily_log.py — Persistent daily activity log & 'What I Done Today' aggregator.

Stores each day's actions, tool calls, chat topics, fired routines, and session
recaps in ``memory/daily/YYYY-MM-DD.json`` using atomic writes, and aggregates
them with Tasks (core/tasks), Routines/Reminders (core/routines), and Facts
learned today (memory/long_term.json) for both the Desktop HUD and the Phone
Web Dashboard.
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import RLock


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = get_base_dir()
DAILY_DIR = BASE_DIR / "memory" / "daily"

_MAX_EVENTS_PER_DAY = 1000
_MAX_DETAIL_CHARS = 240
_KEEP_DAYS = 90
_lock = RLock()
_tracker_lock = RLock()
_tracker_started = False
_app_pending: dict[str, float] = {}
_app_last_flush = 0.0


def _today_str(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts) if ts is not None else datetime.now()
    return dt.strftime("%Y-%m-%d")


def resolve_date(raw: str | None = None) -> str:
    """Resolve 'today', 'yesterday', or 'YYYY-MM-DD' into 'YYYY-MM-DD'."""
    val = str(raw or "").strip().lower()
    if not val or val == "today":
        return _today_str()
    if val == "yesterday":
        return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
        try:
            datetime.strptime(val, "%Y-%m-%d")
            return val
        except ValueError:
            pass
    return _today_str()


def _day_path(date_str: str | None = None) -> Path:
    day = (date_str or _today_str()).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        day = _today_str()
    return DAILY_DIR / f"{day}.json"


def _empty_day(date_str: str) -> dict:
    return {"date": date_str, "events": [], "app_usage": {}, "recap": ""}


def _read_day(date_str: str | None = None) -> dict:
    day = (date_str or _today_str()).strip()
    path = _day_path(day)
    with _lock:
        if not path.exists():
            return _empty_day(day)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("date", day)
                if not isinstance(data.get("events"), list):
                    data["events"] = []
                if not isinstance(data.get("app_usage"), dict):
                    data["app_usage"] = {}
                data.setdefault("recap", "")
                return data
        except Exception as e:
            print(f"[DailyLog] Read error for {day}: {e}")
        return _empty_day(day)


def _write_day(data: dict, date_str: str | None = None) -> None:
    day = data.get("date") or date_str or _today_str()
    path = _day_path(day)
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with _lock:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.03)
    _prune_old_days()


def _prune_old_days() -> None:
    try:
        files = sorted(DAILY_DIR.glob("????-??-??.json"))
        for old in files[:-_KEEP_DAYS]:
            try:
                old.unlink()
            except OSError:
                pass
    except Exception:
        pass


def _clean_text(text: str, limit: int = _MAX_DETAIL_CHARS) -> str:
    s = " ".join(str(text or "").split())
    s = re.sub(r"[\x00-\x1f]", "", s)
    return (s[:limit].rstrip() + "…") if len(s) > limit else s


def record_event(
    kind: str,
    name: str,
    detail: str = "",
    status: str = "done",
    duration_ms: int | None = None,
    date_str: str | None = None,
) -> None:
    """Append one activity event for today (never raises)."""
    try:
        now = time.time()
        day = date_str or _today_str(now)
        entry = {
            "ts": round(now, 2),
            "time": datetime.fromtimestamp(now).strftime("%H:%M"),
            "kind": str(kind or "info")[:24],
            "name": _clean_text(name, 80),
            "detail": _clean_text(detail, _MAX_DETAIL_CHARS),
            "status": str(status or "done")[:24],
        }
        if duration_ms is not None:
            entry["duration_ms"] = max(0, int(duration_ms))
        with _lock:
            doc = _read_day(day)
            events = doc["events"]
            events.append(entry)
            if len(events) > _MAX_EVENTS_PER_DAY:
                doc["events"] = events[-_MAX_EVENTS_PER_DAY:]
            _write_day(doc, day)
    except Exception as e:
        print(f"[DailyLog] Record failed: {e}")


def format_duration(seconds: float | int) -> str:
    sec = max(0, int(round(float(seconds or 0))))
    if sec < 60:
        return f"{sec}s"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m {s}s" if s else f"{mins}m"
    hrs, m = divmod(mins, 60)
    return f"{hrs}h {m}m" if m else f"{hrs}h"


_SKIP_PROCS = {
    "lockapp.exe", "idle", "system idle process", "searchhost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "shellhost.exe",
    "credentialuibroker.exe", "dwm.exe", "msiexec.exe", "enhancedui.exe",
    "openwith.exe", "_unins.tmp", "screentime.exe", "msedgewebview2.exe",
    "copilotapphost.exe", "systemsettingsadminflows.exe",
}
_HIDDEN_USAGE_LABELS = {
    "screentime", "screen time", "startmenuexperiencehost", "shellhost",
    "credentialuibroker", "dwm", "msiexec", "enhancedui", "openwith",
    "_unins.tmp", "msedgewebview2", "copilotapphost", "systemsettingsadminflows",
    "windows shell", "microsoft edge webview2 (app component)",
    "windows settings (administrator actions)",
}
_BROWSER_PREFIX_RE = re.compile(
    r"^(?:google chrome|microsoft edge|firefox|brave browser|brave|opera|safari|arc|comet|vivaldi)\s*·\s*",
    re.IGNORECASE,
)
_APP_ALIASES = {
    "psexpresscore.exe": "Adobe Photoshop Express",
    "whatsapp.exe": "WhatsApp",
    "whatsapp.root.exe": "WhatsApp",
    "applicationframehost.exe": "Windows App Host (app unidentified)",
    "shellhost.exe": "Windows Shell",
    "msedgewebview2.exe": "Microsoft Edge WebView2 (app component)",
    "systemsettings.exe": "Windows Settings",
    "systemsettingsadminflows.exe": "Windows Settings (administrator actions)",
    "snippingtool.exe": "Snipping Tool",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "comet.exe": "Comet",
    "arc.exe": "Arc",
    "vivaldi.exe": "Vivaldi",
    "code.exe": "Visual Studio Code",
    "antigravity.exe": "Antigravity IDE",
    "cursor.exe": "Cursor IDE",
    "notepad.exe": "Notepad",
    "explorer.exe": "File Explorer",
    "windowsterminal.exe": "Terminal",
    "powershell.exe": "PowerShell",
    "cmd.exe": "Command Prompt",
    "spotify.exe": "Spotify",
    "vlc.exe": "VLC",
    "winword.exe": "Word",
    "excel.exe": "Excel",
}


def _usage_display_name(name: str) -> str:
    """Give old and new labels clean, single names without browser-prefix clutter."""
    raw = str(name or "").strip()
    # Strip "Google Chrome · " / "Microsoft Edge · " so each website appears once
    stripped = _BROWSER_PREFIX_RE.sub("", raw).strip()
    if stripped and stripped != raw:
        raw = stripped
    low = raw.casefold()
    if low in ("jarvis / crock", "jarvis", "crock"):
        return "CROCKS"
    if low == "vs code":
        return "Visual Studio Code"
    if low == "antigravity ide":
        return "Antigravity IDE"
    if low == "arduino ide":
        return "Arduino IDE"
    if low == "ltspice":
        return "LTspice"
    if low == "windows app":
        return _APP_ALIASES["applicationframehost.exe"]
    if low == "x":
        return "X (Twitter)"
    return _APP_ALIASES.get(low, _APP_ALIASES.get(low + ".exe", raw))


def _is_hidden_usage(name: str) -> bool:
    low = str(name or "").strip().casefold()
    return low in _HIDDEN_USAGE_LABELS or low in _SKIP_PROCS


_BROWSER_TAB_TAGS = (
    # Chat & Email
    ("whatsapp", "WhatsApp Web"),
    ("gmail", "Gmail"),
    ("outlook", "Outlook"),
    ("google meet", "Google Meet"),
    ("microsoft teams", "Teams"),
    ("slack", "Slack"),
    ("discord", "Discord"),
    ("telegram", "Telegram"),
    ("zoom", "Zoom"),
    # Design
    ("figma", "Figma"),
    ("canva", "Canva"),
    ("behance", "Behance"),
    ("dribbble", "Dribbble"),
    ("pinterest", "Pinterest"),
    ("adobe podcast", "Adobe Podcast"),
    ("adobe", "Adobe"),
    ("photopea", "Photopea"),
    ("pixlr", "Pixlr"),
    ("kapwing", "Kapwing"),
    ("veed", "VEED"),
    ("descript", "Descript"),
    ("runway", "Runway"),
    ("clipchamp", "Clipchamp"),
    ("remove.bg", "Remove.bg"),
    ("elevenlabs", "ElevenLabs"),
    ("murf", "Murf"),
    ("speechify", "Speechify"),
    ("play.ht", "Play.ht"),
    ("playht", "Play.ht"),
    ("wellsaid", "WellSaid Labs"),
    ("lovo", "LOVO"),
    ("naturalreader", "NaturalReader"),
    ("voicemaker", "Voicemaker"),
    ("listnr", "Listnr"),
    ("heygen", "HeyGen"),
    ("synthesia", "Synthesia"),
    ("auphonic", "Auphonic"),
    ("cleanvoice", "Cleanvoice"),
    ("teleprompter", "Teleprompter"),
    ("riverside", "Riverside"),
    ("soundtrap", "Soundtrap"),
    ("midjourney", "Midjourney"),
    ("spline", "Spline"),
    ("rive", "Rive"),
    ("penpot", "Penpot"),
    ("loom", "Loom"),
    ("framer", "Framer"),
    ("miro", "Miro"),
    # Notes & Docs
    ("notion", "Notion"),
    ("google docs", "Google Docs"),
    ("google sheets", "Google Sheets"),
    ("google slides", "Google Slides"),
    ("google drive", "Google Drive"),
    ("google calendar", "Google Calendar"),
    ("trello", "Trello"),
    ("asana", "Asana"),
    ("clickup", "ClickUp"),
    ("linear", "Linear"),
    ("airtable", "Airtable"),
    # Music & Video
    ("youtube", "YouTube"),
    ("netflix", "Netflix"),
    ("spotify", "Spotify"),
    ("prime video", "Prime Video"),
    ("twitch", "Twitch"),
    ("soundcloud", "SoundCloud"),
    # Coding & Tech
    ("github", "GitHub"),
    ("gitlab", "GitLab"),
    ("cloudflare", "Cloudflare"),
    ("vercel", "Vercel"),
    ("supabase", "Supabase"),
    ("firebase", "Firebase"),
    ("stack overflow", "Stack Overflow"),
    ("localhost", "Localhost"),
    # Research / AI / Social
    ("chatgpt", "ChatGPT"),
    ("claude", "Claude"),
    ("gemini", "Gemini"),
    ("perplexity", "Perplexity"),
    ("linkedin", "LinkedIn"),
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("reddit", "Reddit"),
    ("amazon", "Amazon"),
    ("flipkart", "Flipkart"),
)

_BROWSER_GENERIC_TITLES = {
    "", "new tab", "untitled", "about:blank", "chrome", "google chrome",
    "microsoft edge", "edge", "safari", "firefox", "mozilla firefox",
    "brave", "brave browser", "opera", "comet", "arc", "vivaldi",
    "settings", "history", "downloads", "extensions", "bookmarks",
    "incognito", "inprivate", "start page",
}
_EXTRACT_SITE_BROWSERS = {
    "Google Chrome", "Microsoft Edge", "Safari", "Firefox",
    "Brave", "Brave Browser", "Opera", "Comet", "Arc", "Vivaldi",
}
_WIN_BROWSER_PROCS = (
    "chrome.exe", "msedge.exe", "brave.exe", "opera.exe",
    "comet.exe", "arc.exe", "vivaldi.exe", "firefox.exe",
)


def _clean_browser_title(title: str) -> str:
    """Strip browser/profile/unread-count chrome from any browser window title."""
    t = (title or "").replace("\u200b", "").replace("\ufeff", "").strip()
    if not t:
        return ""
    for _ in range(3):
        t = re.sub(
            r"\s*[-–—]\s*(google chrome|microsoft edge|mozilla firefox|firefox|brave browser|brave|opera|comet|arc|vivaldi|safari|personal|work|guest|profile\s*\d+)\s*$",
            "",
            t,
            flags=re.IGNORECASE,
        ).strip()
    # Strip Edge's "and 5 more pages"
    t = re.sub(r"\s+and\s+\d+\s+more\s+pages?\s*$", "", t, flags=re.IGNORECASE).strip()
    # Strip leading unread counters like "(3) "
    t = re.sub(r"^\(\d+\+?\)\s*", "", t).strip()
    return t


def _extract_site_label(cleaned_title: str) -> str:
    """Extract a short, readable website name from a Chrome/Edge tab title."""
    if not cleaned_title or cleaned_title.casefold() in _BROWSER_GENERIC_TITLES:
        return ""
    # Split on common title separators ("Page - Site" or "Page | Site")
    parts = [p.strip() for p in re.split(r"\s+(?:[-–—|•·])\s+", cleaned_title) if p.strip()]
    if not parts:
        return ""
    # Prefer the rightmost non-generic segment (usually the website/brand name)
    cand = parts[-1]
    if len(parts) > 1 and (cand.casefold() in _BROWSER_GENERIC_TITLES or len(cand) <= 1):
        cand = parts[-2]
    # Remove domain scheme/www if a bare URL appears in the title
    cand = re.sub(r"^https?://", "", cand, flags=re.IGNORECASE)
    cand = re.sub(r"^www\.", "", cand, flags=re.IGNORECASE)
    cand = cand.split("/")[0].strip()
    if not cand or cand.casefold() in _BROWSER_GENERIC_TITLES:
        return ""
    return _clean_text(cand, 26)


_DOMAIN_ALIASES = (
    ("mail.google.com", "Gmail"),
    ("drive.google.com", "Google Drive"),
    ("docs.google.com/spreadsheets", "Google Sheets"),
    ("docs.google.com/presentation", "Google Slides"),
    ("docs.google.com", "Google Docs"),
    ("meet.google.com", "Google Meet"),
    ("calendar.google.com", "Google Calendar"),
    ("gemini.google.com", "Gemini"),
    ("web.whatsapp.com", "WhatsApp Web"),
    ("canva.com", "Canva"),
    ("canva.link", "Canva"),
    ("figma.com", "Figma"),
    ("notion.so", "Notion"),
    ("notion.site", "Notion"),
    ("github.com", "GitHub"),
    ("gitlab.com", "GitLab"),
    ("cloudflare.com", "Cloudflare"),
    ("dash.cloudflare.com", "Cloudflare"),
    ("vercel.com", "Vercel"),
    ("supabase.com", "Supabase"),
    ("firebase.google.com", "Firebase"),
    ("stackoverflow.com", "Stack Overflow"),
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("netflix.com", "Netflix"),
    ("primevideo.com", "Prime Video"),
    ("spotify.com", "Spotify"),
    ("twitch.tv", "Twitch"),
    ("soundcloud.com", "SoundCloud"),
    ("instagram.com", "Instagram"),
    ("facebook.com", "Facebook"),
    ("linkedin.com", "LinkedIn"),
    ("reddit.com", "Reddit"),
    ("tiktok.com", "TikTok"),
    ("twitter.com", "X (Twitter)"),
    ("x.com", "X (Twitter)"),
    ("chat.openai.com", "ChatGPT"),
    ("chatgpt.com", "ChatGPT"),
    ("claude.ai", "Claude"),
    ("perplexity.ai", "Perplexity"),
    ("podcast.adobe.com", "Adobe Podcast"),
    ("elevenlabs.io", "ElevenLabs"),
    ("murf.ai", "Murf"),
    ("speechify.com", "Speechify"),
    ("play.ht", "Play.ht"),
    ("wellsaidlabs.com", "WellSaid Labs"),
    ("lovo.ai", "LOVO"),
    ("naturalreaders.com", "NaturalReader"),
    ("voicemaker.in", "Voicemaker"),
    ("heygen.com", "HeyGen"),
    ("synthesia.io", "Synthesia"),
    ("auphonic.com", "Auphonic"),
    ("cleanvoice.ai", "Cleanvoice"),
    ("riverside.fm", "Riverside"),
    ("soundtrap.com", "Soundtrap"),
    ("photopea.com", "Photopea"),
    ("pixlr.com", "Pixlr"),
    ("kapwing.com", "Kapwing"),
    ("veed.io", "VEED"),
    ("descript.com", "Descript"),
    ("runwayml.com", "Runway"),
    ("clipchamp.com", "Clipchamp"),
    ("remove.bg", "Remove.bg"),
    ("midjourney.com", "Midjourney"),
    ("spline.design", "Spline"),
    ("rive.app", "Rive"),
    ("penpot.app", "Penpot"),
    ("loom.com", "Loom"),
    ("behance.net", "Behance"),
    ("dribbble.com", "Dribbble"),
    ("pinterest.com", "Pinterest"),
    ("slack.com", "Slack"),
    ("discord.com", "Discord"),
    ("teams.microsoft.com", "Teams"),
    ("zoom.us", "Zoom"),
    ("web.telegram.org", "Telegram"),
    ("outlook.live.com", "Outlook"),
    ("outlook.office.com", "Outlook"),
    ("trello.com", "Trello"),
    ("asana.com", "Asana"),
    ("clickup.com", "ClickUp"),
    ("linear.app", "Linear"),
    ("airtable.com", "Airtable"),
    ("miro.com", "Miro"),
    ("stripe.com", "Stripe"),
    ("amazon.", "Amazon"),
    ("flipkart.com", "Flipkart"),
    ("wikipedia.org", "Wikipedia"),
)

_UIA_LOCAL = threading.local()


def _site_from_url(url: str) -> str:
    """Turn a browser address-bar URL into a clean site name (e.g. canva.com -> Canva)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    low = raw.casefold()
    if low.startswith(("chrome://", "edge://", "about:", "chrome-extension://", "file://", "brave://", "opera://", "vivaldi://", "arc://", "comet://", "safari-resource://", "favorites://")):
        return ""
    no_scheme = re.sub(r"^https?://", "", raw, flags=re.IGNORECASE)
    no_scheme = re.sub(r"^www\.", "", no_scheme, flags=re.IGNORECASE)
    low_ns = no_scheme.casefold()
    # Match known host/path aliases first (handles docs.google.com/spreadsheets, canva.com, etc.)
    for prefix, label in _DOMAIN_ALIASES:
        if low_ns.startswith(prefix) or low_ns.split("/")[0].endswith("." + prefix):
            return label
    host = low_ns.split("/")[0].split("?")[0].split(":")[0].strip()
    if not host or "." not in host:
        return "Localhost" if host == "localhost" else ""
    # Strip common generic subdomains ("app.", "dash.", "studio.", "web.")
    parts = [p for p in host.split(".") if p]
    while len(parts) > 2 and parts[0] in ("www", "app", "dash", "studio", "web", "m", "portal", "my"):
        parts.pop(0)
    brand = parts[0] if len(parts) <= 2 else parts[-2]
    if not brand or brand in ("newtab", "localhost"):
        return ""
    return _clean_text(brand.replace("-", " ").title(), 26)


def _read_windows_browser_url(hwnd: int) -> str:
    """Read active address bar URL from Chrome/Edge on Windows via UI Automation.

    Uses a targeted AND condition first so rich web pages (Canva, Notion, Docs)
    with many Edit controls inside the DOM never hide the browser address bar.
    """
    try:
        import comtypes
        import comtypes.client

        uia = getattr(_UIA_LOCAL, "uia", None)
        if uia is None:
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            _UIA_LOCAL.mod = mod
            uia = comtypes.client.CreateObject(mod.CUIAutomation, interface=mod.IUIAutomation)
            _UIA_LOCAL.uia = uia
        mod = _UIA_LOCAL.mod

        root = uia.ElementFromHandle(hwnd)
        if not root:
            return ""

        def _value_of(el) -> str:
            try:
                # UIA_ValuePatternId = 10002
                pat = el.GetCurrentPattern(10002)
                vp = pat.QueryInterface(mod.IUIAutomationValuePattern)
                return str(vp.CurrentValue or "").strip()
            except Exception:
                return ""

        # Fast exact lookup: UIA_ControlTypePropertyId=30003 (Edit=50004)
        # AND UIA_NamePropertyId=30005 ("Address and search bar")
        edit_cond = uia.CreatePropertyCondition(30003, 50004)
        for addr_name in ("Address and search bar", "Search or enter web address"):
            name_cond = uia.CreatePropertyCondition(30005, addr_name)
            both = uia.CreateAndCondition(edit_cond, name_cond)
            el = root.FindFirst(4, both)  # TreeScope_Descendants = 4
            if el:
                val = _value_of(el)
                if val:
                    return val

        # Fallback scan (up to 60 Edit controls) for localized Chrome/Edge labels
        edits = root.FindAll(4, edit_cond)
        if not edits:
            return ""
        count = min(edits.Length, 60)
        for i in range(count):
            el = edits.GetElement(i)
            name = (el.CurrentName or "").casefold()
            if "address" in name or "search bar" in name or "web address" in name or name == "url":
                val = _value_of(el)
                if val:
                    return val
        return ""
    except Exception:
        return ""


def _friendly_browser_name(base: str, title: str, url: str = "") -> str:
    # 1. Exact domain from active browser URL (catches Canva "Doc", Notion, Stripe, etc.)
    if url and base in _EXTRACT_SITE_BROWSERS:
        site = _site_from_url(url)
        if site:
            return f"{base} · {site}"
        # Explicit internal browser page (chrome://newtab, edge://settings, etc.)
        low_u = url.strip().casefold()
        if low_u.startswith(("chrome://", "edge://", "about:", "chrome-extension://")):
            return base
    elif url:
        # Other browsers: match only known sites
        low_u = re.sub(r"^https?://(www\.)?", "", url.strip(), flags=re.IGNORECASE).casefold()
        for prefix, label in _DOMAIN_ALIASES:
            if low_u.startswith(prefix) or low_u.split("/")[0].endswith("." + prefix):
                return f"{base} · {label}"
    # 2. Fallback to window title matching
    cleaned = _clean_browser_title(title)
    low_t = cleaned.casefold()
    for key, tag in _BROWSER_TAB_TAGS:
        if key in low_t:
            return f"{base} · {tag}"
    if "twitter" in low_t or "x.com" in low_t or re.search(r"(?:^|\s)[/|•·-]\s*x$", low_t):
        return f"{base} · X"
    if base in _EXTRACT_SITE_BROWSERS:
        site = _extract_site_label(cleaned)
        if site:
            return f"{base} · {site}"
    return base


def _friendly_app_name(proc_name: str, title: str, url: str = "") -> str:
    low_p = (proc_name or "").strip().lower()
    low_t = (title or "").strip().lower()
    if low_p in _SKIP_PROCS:
        return ""
    if "whatsapp" in low_p or ("applicationframehost" in low_p and "whatsapp" in low_t):
        return "WhatsApp"
    if low_p in _WIN_BROWSER_PROCS:
        base = _APP_ALIASES.get(low_p, proc_name.removesuffix(".exe").title())
        return _friendly_browser_name(base, title, url=url)
    if low_p in ("python.exe", "pythonw.exe") and ("jarvis" in low_t or "crock" in low_t or "mark lviii" in low_t):
        return "CROCKS"
    if low_p in _APP_ALIASES:
        return _APP_ALIASES[low_p]
    stem = (proc_name or "").removesuffix(".exe").removesuffix(".EXE").strip()
    return stem.title() if stem else _clean_text(title, 36)


_MAC_SKIP_APPS = {"loginwindow", "screensaverengine", "screencaptureui"}
_MAC_CHROMIUM_BROWSERS = ("google chrome", "microsoft edge", "brave browser", "arc", "opera", "comet", "vivaldi")


def _sample_macos_foreground_app() -> str:
    """Return friendly name of the frontmost app on macOS using osascript."""
    import subprocess

    try:
        res = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get name of first application process whose frontmost is true',
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode != 0:
            return ""
        app = (res.stdout or "").strip()
        if not app or app.casefold() in _MAC_SKIP_APPS:
            return ""
        low = app.casefold()
        title = ""
        url = ""
        # Best-effort active tab title + URL (silently skipped if Automation permission isn't granted)
        if low == "safari":
            tab_script = 'tell application "Safari" to if (count of windows) > 0 then get name of current tab of front window'
            url_script = 'tell application "Safari" to if (count of windows) > 0 then get URL of current tab of front window'
        elif low in _MAC_CHROMIUM_BROWSERS:
            tab_script = f'tell application "{app}" to if (count of windows) > 0 then get title of active tab of front window'
            url_script = f'tell application "{app}" to if (count of windows) > 0 then get URL of active tab of front window'
        else:
            tab_script = ""
            url_script = ""
        if url_script:
            try:
                ures = subprocess.run(
                    ["osascript", "-e", url_script],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if ures.returncode == 0:
                    url = (ures.stdout or "").strip()
            except Exception:
                url = ""
        if tab_script:
            try:
                tres = subprocess.run(
                    ["osascript", "-e", tab_script],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if tres.returncode == 0:
                    title = (tres.stdout or "").strip()
            except Exception:
                title = ""
        if tab_script:
            return _friendly_browser_name(app, title, url=url)
        return _clean_text(app, 60)
    except Exception:
        return ""


def _sample_foreground_app() -> str:
    """Return friendly name of the currently active desktop window (Windows / macOS)."""
    sys_name = platform.system()
    if sys_name == "Darwin":
        return _sample_macos_foreground_app()
    if sys_name != "Windows":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        import psutil

        user32 = ctypes.WinDLL("user32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        proc = psutil.Process(int(pid.value)).name()
        length = user32.GetWindowTextLengthW(hwnd)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value or ""
        url = ""
        if proc.strip().lower() in _WIN_BROWSER_PROCS:
            url = _read_windows_browser_url(hwnd)
        return _friendly_app_name(proc, title, url=url)
    except Exception:
        return ""


def record_app_usage(app_name: str, seconds: float, date_str: str | None = None) -> None:
    """Add active seconds for ``app_name`` into today's persistent log."""
    name = _clean_text(app_name, 60)
    secs = float(seconds or 0.0)
    if not name or secs <= 0:
        return
    try:
        day = date_str or _today_str()
        with _lock:
            doc = _read_day(day)
            usage = doc["app_usage"]
            usage[name] = round(float(usage.get(name) or 0.0) + secs, 1)
            if doc.get("recap") and not doc.get("recap_seconds"):
                doc["recap"] = ""
            _write_day(doc, day)
    except Exception as e:
        print(f"[DailyLog] App usage write failed: {e}")


def flush_app_usage(force_date: str | None = None) -> None:
    """Flush buffered active app seconds to disk."""
    global _app_last_flush
    with _tracker_lock:
        if not _app_pending:
            return
        pending = dict(_app_pending)
        _app_pending.clear()
        _app_last_flush = time.monotonic()
    day = force_date or _today_str()
    try:
        with _lock:
            doc = _read_day(day)
            usage = doc["app_usage"]
            for k, v in pending.items():
                if v > 0:
                    usage[k] = round(float(usage.get(k) or 0.0) + v, 1)
            if doc.get("recap") and not doc.get("recap_seconds"):
                doc["recap"] = ""
            _write_day(doc, day)
    except Exception as e:
        print(f"[DailyLog] App usage flush failed: {e}")


def start_app_tracker(poll_seconds: float = 5.0) -> None:
    """Start a lightweight background thread recording foreground laptop app time."""
    global _tracker_started, _app_last_flush
    with _tracker_lock:
        if _tracker_started:
            return
        _tracker_started = True
        _app_last_flush = time.monotonic()

    interval = max(2.0, min(30.0, float(poll_seconds)))

    def _loop():
        last_ts = time.monotonic()
        last_day = _today_str()
        while True:
            time.sleep(interval)
            now_mono = time.monotonic()
            dt = max(0.5, min(interval * 2.5, now_mono - last_ts))
            last_ts = now_mono
            cur_day = _today_str()
            if cur_day != last_day:
                flush_app_usage(last_day)
                last_day = cur_day
            app = _sample_foreground_app()
            if app:
                with _tracker_lock:
                    _app_pending[app] = _app_pending.get(app, 0.0) + dt
                    need_flush = (now_mono - _app_last_flush) >= 25.0
                if need_flush:
                    flush_app_usage(cur_day)

    threading.Thread(target=_loop, daemon=True, name="daily-app-tracker").start()


def _tasks_for_day(day: str) -> tuple[list[dict], float]:
    """Return (tasks_today, total_seconds_spent) from core/tasks/store.py."""
    tasks_dir = BASE_DIR / "memory" / "tasks"
    if not tasks_dir.exists():
        return [], 0.0
    try:
        from core.tasks.store import TaskStore
        all_tasks = TaskStore(tasks_dir).all()
    except Exception:
        return [], 0.0

    rows: list[dict] = []
    total_sec = 0.0
    for t in all_tasks:
        stamps = [float(t.get(k) or 0) for k in ("finished", "started", "created") if t.get(k)]
        if not any(_today_str(ts) == day for ts in stamps):
            continue
        secs = float((t.get("used") or {}).get("seconds") or 0.0)
        total_sec += secs
        ts = float(t.get("finished") or t.get("started") or t.get("created") or 0)
        rows.append({
            "id": t.get("id", ""),
            "title": t.get("title") or t.get("task", "")[:70],
            "status": t.get("status", ""),
            "agent": t.get("agent", "general"),
            "seconds": round(secs, 1),
            "duration": format_duration(secs),
            "time": datetime.fromtimestamp(ts).strftime("%H:%M") if ts else "",
            "result": _clean_text(t.get("result") or t.get("error") or "", 180),
        })
    rows.reverse()
    return rows, total_sec


def _routines_for_day(day: str) -> tuple[list[dict], list[dict]]:
    """Return (fired_today, upcoming_today) from RoutineEngine or routines.json."""
    items: list[dict] = []
    try:
        from core.routines import desktop as _rdesk
        eng = _rdesk.engine()
        if eng is not None:
            items = eng.list()
    except Exception:
        items = []

    if not items:
        rpath = BASE_DIR / "memory" / "routines.json"
        if rpath.exists():
            try:
                doc = json.loads(rpath.read_text(encoding="utf-8"))
                items = doc.get("routines", []) if isinstance(doc, dict) else []
            except Exception:
                items = []

    fired: list[dict] = []
    upcoming: list[dict] = []
    now = time.time()
    for r in items:
        if not isinstance(r, dict):
            continue
        last_run = float(r.get("last_run") or 0)
        if last_run and _today_str(last_run) == day:
            fired.append({
                "id": r.get("id", ""),
                "name": r.get("name", ""),
                "kind": r.get("builtin") or r.get("kind", ""),
                "time": datetime.fromtimestamp(last_run).strftime("%H:%M"),
                "result": str(r.get("last_result") or ""),
                "text": _clean_text(r.get("text") or "", 120),
            })
        nxt = float(r.get("next_ts") or 0)
        if r.get("enabled") and nxt >= now and _today_str(nxt) == day:
            upcoming.append({
                "id": r.get("id", ""),
                "name": r.get("name", ""),
                "kind": r.get("builtin") or r.get("kind", ""),
                "time": datetime.fromtimestamp(nxt).strftime("%H:%M"),
                "text": _clean_text(r.get("text") or "", 120),
            })
    fired.sort(key=lambda x: x["time"], reverse=True)
    upcoming.sort(key=lambda x: x["time"])
    return fired, upcoming


def _memories_for_day(day: str) -> list[dict]:
    try:
        from memory.memory_manager import all_entries_for_ui
        return [r for r in all_entries_for_ui() if r.get("updated") == day]
    except Exception:
        return []


def record_assignment(key, item):
    with _lock:
        day = _today_str()
        doc = _read_day(day)
        entries = doc.setdefault("assignments", {})
        if key in entries:
            return False
        entries[key] = item
        _write_day(doc, day)
        return True


def activity_category(app_name: str) -> str:
    """Universal, general-purpose activity group inferred from app or site name."""
    name = app_name.casefold()
    for category, names in (
        ("Communication", (
            "whatsapp", "gmail", "outlook", "teams", "slack", "discord",
            "zoom", "telegram", "google meet", "mail", "messages", "skype",
        )),
        ("Social Media", (
            "instagram", "facebook", "linkedin", "reddit", "tiktok",
            "twitter", "x.com", " · x", "x (twitter)", "snapchat",
        )),
        ("Video Editing", (
            "premiere", "after effects", "final cut", "davinci", "capcut",
            "imovie", "filmora", "camtasia", "screenflow", "vegas pro",
            "sony vegas", "blender", "cinema 4d", "maya", "houdini", "nuke",
            "clipchamp", "kapwing", "veed", "descript", "runway", "obs studio",
            "obs64", "loom", "inshot", "resolve",
        )),
        ("Audio & Voice", (
            "audition", "audacity", "logic pro", "ableton", "garageband",
            "fl studio", "pro tools", "reaper", "cubase", "studio one",
            "riverside", "soundtrap", "elevenlabs", "murf", "speechify",
            "play.ht", "playht", "wellsaid", "lovo", "naturalreader",
            "voicemaker", "listnr", "heygen", "synthesia", "adobe podcast",
            "auphonic", "cleanvoice", "teleprompter", "voice memo",
            "voice recorder", "sound recorder", "quicktime", "voiceover",
            "narrat", "podcast", "krisp",
        )),
        ("Design", (
            "photoshop", "psexpress", "illustrator", "figma", "canva",
            "indesign", "lightroom", "adobe", "sketch", "affinity",
            "behance", "dribbble", "pinterest", "photos", "gimp", "krita",
            "coreldraw", "inkscape", "procreate", "pixelmator", "darktable",
            "rawtherapee", "capture one", "photopea", "pixlr", "mspaint",
            "paint.net", "paint 3d", "picsart", "snapseed", "remove.bg",
            "midjourney", "penpot", "rive", "spline",
        )),
        ("Productivity", (
            "notion", "notepad", "obsidian", "word", "excel", "powerpoint",
            "keynote", "onenote", "google docs", "google sheets", "google slides",
            "google drive", "google calendar", "trello", "asana", "clickup",
            "linear", "jira", "miro", "airtable", "acrobat", "monday",
            "quickbooks", "zoho", "stripe",
        )),
        ("Entertainment", (
            "youtube", "spotify", "vlc", "netflix", "prime video", "steam",
            "twitch", "soundcloud", "apple music", "vimeo", "hotstar",
        )),
        ("Coding & Dev", (
            "vs code", "visual studio code", "cursor", "antigravity", "github",
            "gitlab", "cloudflare", "vercel", "supabase", "firebase",
            "stack overflow", "localhost", "webflow", "framer",
            "pycharm", "python", "terminal", "powershell",
            "command prompt", "arduino", "ltspice", "pcbnew", "kicad", "teensy",
        )),
        ("System", (
            "file explorer", "finder", "windows app", "windows shell",
            "windows settings", "system settings", "webview2", "msedgewebview",
            "snipping tool", "snippingtool", "shellhost", "startmenuexperiencehost",
            "systemsettings", "credentialuibroker", "msiexec", "enhancedui",
            "openwith", "dwm", "_unins", "crocks", "jarvis / crock",
            "screen time", "screentime",
        )),
        ("Research", (
            "chrome", "edge", "firefox", "brave", "opera", "safari", "comet",
            "arc", "copilot", "chatgpt", "claude", "gemini", "perplexity",
            "amazon", "flipkart", "wikipedia",
        )),
    ):
        if any(token in name for token in names):
            return category
    return "Other"


def get_today_summary(date_str: str | None = None) -> dict:
    """Aggregate everything done and scheduled for ``date_str`` (default today)."""
    day = (date_str or _today_str()).strip()
    if day == _today_str():
        flush_app_usage(day)
    doc = _read_day(day)
    events = list(reversed(doc.get("events") or []))
    tasks, task_secs = _tasks_for_day(day)
    fired, upcoming = _routines_for_day(day)
    memories = _memories_for_day(day)

    # Merge old and new labels at read time, hide tracker/OS noise, and keep the
    # original browser category when stripping "Google Chrome · " / "Microsoft Edge · ".
    raw_usage: dict[str, float] = {}
    label_cats: dict[str, str] = {}
    for name, seconds in (doc.get("app_usage") or {}).items():
        if _is_hidden_usage(name):
            continue
        label = _usage_display_name(name)
        if _is_hidden_usage(label):
            continue
        secs = float(seconds or 0)
        if secs <= 0:
            continue
        cat = activity_category(name)
        if cat == "Other":
            cat = activity_category(label)
        raw_usage[label] = raw_usage.get(label, 0.0) + secs
        if label not in label_cats or (label_cats[label] == "Other" and cat != "Other"):
            label_cats[label] = cat
    sorted_usage = sorted(
        ((str(k), float(v or 0.0)) for k, v in raw_usage.items() if float(v or 0.0) >= 1.0),
        key=lambda kv: kv[1],
        reverse=True,
    )
    total_laptop_secs = sum(v for _, v in sorted_usage)
    max_app_secs = sorted_usage[0][1] if sorted_usage else 1.0
    app_usage = [
        {
            "app": k,
            "category": label_cats.get(k, activity_category(k)),
            "seconds": round(v, 1),
            "duration": format_duration(v),
            "pct": round((v / max(total_laptop_secs, 1.0)) * 100, 1),
            "bar_pct": max(3, int(round((v / max(max_app_secs, 1.0)) * 100))),
        }
        for k, v in sorted_usage
    ]
    category_totals: dict[str, float] = {}
    for name, seconds in sorted_usage:
        category = label_cats.get(name, activity_category(name))
        category_totals[category] = category_totals.get(category, 0.0) + seconds
    category_usage = [
        {"app": category, "seconds": round(seconds, 1),
         "duration": format_duration(seconds),
         "pct": round(seconds / max(total_laptop_secs, 1.0) * 100, 1),
         "bar_pct": seconds / max(total_laptop_secs, 1.0) * 100}
        for category, seconds in sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
    ]
    top_app = sorted_usage[0][0] if sorted_usage else "—"

    tool_events = [e for e in events if e.get("kind") == "tool"]
    chat_events = [e for e in events if e.get("kind") == "chat"]
    tasks_done = sum(1 for t in tasks if t.get("status") == "done")
    tasks_active = sum(1 for t in tasks if t.get("status") in ("queued", "scheduled", "running", "waiting_quota"))

    return {
        "date": day,
        "recap": str(doc.get("recap") or "").strip(),
        "stats": {
            "tasks_done": tasks_done,
            "tasks_active": tasks_active,
            "task_time": format_duration(task_secs),
            "task_seconds": round(task_secs, 1),
            "laptop_time": format_duration(total_laptop_secs),
            "laptop_seconds": round(total_laptop_secs, 1),
            "top_app": top_app,
            "tools_run": len(tool_events),
            "chats": len(chat_events),
            "reminders_fired": len(fired),
            "reminders_upcoming": len(upcoming),
            "memories_added": len(memories),
            "total_events": len(events),
        },
        "app_usage": app_usage,
        "category_usage": category_usage,
        "assignments": list((doc.get("assignments") or {}).values()),
        "tasks": tasks,
        "reminders_fired": fired,
        "reminders_upcoming": upcoming,
        "events": events[:120],
        "memories": memories[:50],
    }


def _fallback_recap(summary: dict) -> str:
    st = summary["stats"]
    lines = [
        f"• Laptop active time: {st.get('laptop_time', '0s')} (top app: {st.get('top_app', '—')}).",
        f"• Completed {st['tasks_done']} task(s) ({st['task_time']} total task time); {st['tasks_active']} active.",
        f"• Ran {st['tools_run']} assistant action(s) across {st['chats']} request(s).",
        f"• {st['reminders_fired']} routine/reminder(s) ran today; {st['reminders_upcoming']} upcoming.",
    ]
    if st["memories_added"]:
        lines.append(f"• Saved {st['memories_added']} new personal fact(s) to memory.")
    if summary.get("tasks"):
        top = ", ".join(t["title"][:40] for t in summary["tasks"][:3])
        lines.append(f"• Top tasks: {top}.")
    return "\n".join(lines)


def generate_ai_recap(date_str: str | None = None) -> str:
    """Summarize today's activity with Gemini (or local fallback) and cache it."""
    day = (date_str or _today_str()).strip()
    summary = get_today_summary(day)
    st = summary["stats"]
    if st["total_events"] == 0 and not summary["tasks"] and not summary["reminders_fired"] and not summary["memories"] and not summary.get("app_usage"):
        recap = "No assistant or laptop activity has been recorded yet today."
    else:
        payload = {
            "date": day,
            "stats": st,
            "app_usage": [{"app": a["app"], "duration": a["duration"], "pct": a["pct"]}
                          for a in summary.get("app_usage", [])[:10]],
            "tasks": [{"title": t["title"], "status": t["status"], "duration": t["duration"]}
                      for t in summary["tasks"][:12]],
            "reminders_fired": [{"time": r["time"], "name": r["name"]} for r in summary["reminders_fired"][:12]],
            "reminders_upcoming": [{"time": r["time"], "name": r["name"]} for r in summary["reminders_upcoming"][:12]],
        }
        prompt = (
            "Write a concise, clear 'What You Did Today' summary for the user based ONLY on this JSON data. "
            "Use 3 to 5 short bullet points covering completed tasks/time spent, app usage, and "
            "reminders done or still upcoming. Do not invent anything not in the data.\n\n"
            + json.dumps(payload, ensure_ascii=False)
        )
        recap = ""
        try:
            from core import gemini
            recap = (gemini.text(prompt, tier=gemini.FAST, timeout_ms=15_000) or "").strip()
        except Exception as e:
            print(f"[DailyLog] AI recap failed: {e}")
        if not recap:
            recap = _fallback_recap(summary)

    with _lock:
        doc = _read_day(day)
        doc["recap"] = recap
        doc["recap_seconds"] = st["laptop_seconds"]
        _write_day(doc, day)
    return recap


def format_today_text(summary: dict | None = None) -> str:
    """Human-readable text representation for the HUD content panel or voice."""
    s = summary or get_today_summary()
    st = s["stats"]
    out = [
        f"DATE: {s['date']}",
        f"Laptop time: {st.get('laptop_time', '0s')} (top: {st.get('top_app', '—')})",
        f"Tasks done: {st['tasks_done']} (active: {st['tasks_active']}, time: {st['task_time']})",
        f"Actions run: {st['tools_run']}  |  Requests: {st['chats']}  |  "
        f"Reminders: {st['reminders_fired']} done, {st['reminders_upcoming']} upcoming",
    ]
    if s.get("app_usage"):
        out += ["", "LAPTOP APP USAGE:"]
        for a in s["app_usage"]:
            out.append(f"  • {a['app']}: {a['duration']} ({a['pct']}%)")
    if s.get("recap"):
        out += ["", "RECAP:", s["recap"]]
    if s["tasks"]:
        out += ["", "TASKS TODAY:"]
        for t in s["tasks"][:10]:
            out.append(f"  • [{t['status'].upper()}] {t['title']} ({t['duration']})")
    if s["reminders_upcoming"]:
        out += ["", "UPCOMING TODAY:"]
        for r in s["reminders_upcoming"][:10]:
            out.append(f"  • {r['time']} — {r['name']}")
    return "\n".join(out)
