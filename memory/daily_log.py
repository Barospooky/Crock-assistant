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


_SKIP_PROCS = {"lockapp.exe", "idle", "system idle process", "searchhost.exe", "shellexperiencehost.exe"}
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
    """Give old saved process labels the same names as new samples."""
    low = name.strip().casefold()
    if low in ("jarvis / crock", "jarvis", "crock"):
        return "CROCKS"
    if low == "vs code":
        return "Visual Studio Code"
    if low == "windows app":
        return _APP_ALIASES["applicationframehost.exe"]
    return _APP_ALIASES.get(low, _APP_ALIASES.get(low + ".exe", name))


_BROWSER_TAB_TAGS = (
    ("notion", "Notion"),
    ("whatsapp", "WhatsApp Web"),
    ("youtube", "YouTube"),
    ("github", "GitHub"),
    ("gmail", "Gmail"),
    ("figma", "Figma"),
    ("canva", "Canva"),
)


def _friendly_browser_name(base: str, title: str) -> str:
    low_t = (title or "").strip().lower()
    for key, tag in _BROWSER_TAB_TAGS:
        if key in low_t:
            return f"{base} · {tag}"
    return base


def _friendly_app_name(proc_name: str, title: str) -> str:
    low_p = (proc_name or "").strip().lower()
    low_t = (title or "").strip().lower()
    if low_p in _SKIP_PROCS:
        return ""
    if "whatsapp" in low_p or ("applicationframehost" in low_p and "whatsapp" in low_t):
        return "WhatsApp"
    if low_p in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe"):
        base = _APP_ALIASES.get(low_p, proc_name.removesuffix(".exe"))
        return _friendly_browser_name(base, title)
    if low_p in ("python.exe", "pythonw.exe") and ("jarvis" in low_t or "crock" in low_t or "mark lviii" in low_t):
        return "CROCKS"
    if low_p in _APP_ALIASES:
        return _APP_ALIASES[low_p]
    stem = (proc_name or "").removesuffix(".exe").removesuffix(".EXE").strip()
    return stem.title() if stem else _clean_text(title, 36)


_MAC_SKIP_APPS = {"loginwindow", "screensaverengine", "screencaptureui"}
_MAC_CHROMIUM_BROWSERS = ("google chrome", "microsoft edge", "brave browser", "arc", "opera")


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
        # Best-effort active tab title (silently skipped if Automation permission isn't granted)
        if low == "safari":
            tab_script = 'tell application "Safari" to if (count of windows) > 0 then get name of current tab of front window'
        elif low in _MAC_CHROMIUM_BROWSERS:
            tab_script = f'tell application "{app}" to if (count of windows) > 0 then get title of active tab of front window'
        else:
            tab_script = ""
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
            return _friendly_browser_name(app, title)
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
        return _friendly_app_name(proc, title)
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
    """Simple everyday activity group inferred from app/tab name."""
    name = app_name.casefold()
    for category, names in (
        ("Chat & Email", (
            "whatsapp", "gmail", "outlook", "teams", "slack", "discord",
            "zoom", "telegram", "google meet", "mail", "messages",
        )),
        ("Design", (
            "photoshop", "psexpress", "illustrator", "figma", "canva",
            "indesign", "lightroom", "adobe xd", "premiere", "after effects",
            "davinci", "capcut", "blender", "audition", "sketch", "affinity",
            "framer", "behance", "dribbble", "pinterest", "photos", "acrobat",
        )),
        ("Notes & Docs", (
            "notion", "notepad", "obsidian", "word", "excel", "powerpoint",
            "onenote", "google docs", "google sheets", "google slides",
            "trello", "asana", "clickup", "linear", "jira", "miro", "airtable",
        )),
        ("Music & Video", (
            "youtube", "spotify", "vlc", "netflix", "steam", "twitch",
            "soundcloud", "apple music", "vimeo",
        )),
        ("Coding & Tech", (
            "vs code", "visual studio code", "cursor", "antigravity", "github",
            "gitlab", "pycharm", "python", "terminal", "powershell",
            "command prompt", "arduino", "ltspice", "pcbnew", "kicad", "teensy",
        )),
        ("System", (
            "file explorer", "windows app", "windows shell", "windows settings",
            "webview2", "msedgewebview", "snipping tool", "snippingtool",
            "shellhost", "startmenuexperiencehost", "systemsettings",
            "credentialuibroker", "msiexec", "enhancedui", "openwith", "dwm",
            "_unins", "crocks", "jarvis / crock",
        )),
        ("Research", (
            "chrome", "edge", "firefox", "brave", "opera", "safari", "comet",
            "arc", "copilot", "chatgpt", "claude", "gemini", "perplexity",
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

    # Merge old and new labels at read time, preserving saved durations.
    raw_usage = {}
    for name, seconds in (doc.get("app_usage") or {}).items():
        label = _usage_display_name(name)
        raw_usage[label] = raw_usage.get(label, 0.0) + float(seconds or 0)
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
            "category": activity_category(k),
            "seconds": round(v, 1),
            "duration": format_duration(v),
            "pct": round((v / max(total_laptop_secs, 1.0)) * 100, 1),
            "bar_pct": max(3, int(round((v / max(max_app_secs, 1.0)) * 100))),
        }
        for k, v in sorted_usage
    ]
    category_totals: dict[str, float] = {}
    for name, seconds in sorted_usage:
        category = activity_category(name)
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
