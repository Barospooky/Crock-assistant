"""Managed one-time reminders. SQLite stores desired state before side effects."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
import re
import math
from contextlib import contextmanager
from datetime import datetime, timedelta

from core.paths import data

_LOCK = threading.RLock()


def db_path():
    return data("memory", "reminders.sqlite3")


@contextmanager
def _db():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS reminders (id TEXT PRIMARY KEY, record TEXT NOT NULL)")
    try:
        with db:
            yield db
    finally:
        db.close()


def _save(record):
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT record FROM reminders WHERE id=?", (record["id"],)).fetchone()
        if old:
            old = json.loads(old[0])
            if old.get("revision") == record["revision"] and old.get("fired_at"):
                record["fired_at"] = old["fired_at"]
        db.execute("INSERT OR REPLACE INTO reminders VALUES (?, ?)", (record["id"], json.dumps(record)))


def get(rid):
    with _db() as db:
        row = db.execute("SELECT record FROM reminders WHERE id=?", (rid,)).fetchone()
    if not row:
        raise ValueError("Reminder not found. Refresh the reminder list and choose its ID.")
    return json.loads(row[0])


def list_reminders():
    with _db() as db:
        rows = [json.loads(row[0]) for row in db.execute("SELECT record FROM reminders")]
    for row in rows:
        row["display_state"] = ("due" if row["state"] == "upcoming" and row["timestamp"] <= time.time()
                                else row["state"])
    return sorted(rows, key=lambda row: row["timestamp"])


def _target(value):
    target = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    target = target.astimezone()
    if target.timestamp() <= time.time() + 5:
        raise ValueError("Choose a time at least a few seconds in the future.")
    return target


def _default_destination():
    from memory.config_manager import get_plugin_config
    return "both" if get_plugin_config("calendar_reminders").get("enabled") else "desktop"


def relative_text(message):
    """Recognize explicit English relative requests, not arbitrary date prose."""
    numbers = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
               "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
               "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60, "an": 1, "a": 1}
    amount = r"(?:\d+(?:\.\d+)?|" + "|".join(numbers) + r")"
    duration = rf"(?P<n>{amount})\s*(?P<u>minutes?|mins?|hours?|hrs?)\b"
    text = str(message).strip()
    found = re.match(rf"^(?:please\s+)?(?:remind\s+me\s+)?(?:in|after)\s+{duration}\s*[,.:;-]?\s*(?P<title>.*)$", text, re.I)
    if not found:
        found = re.match(rf"^(?P<title>.+?)\s+(?:in|after)\s+{duration}\s*[.!]?$", text, re.I)
    if not found:
        return None
    n = found["n"].lower()
    minutes = float(numbers[n]) if n in numbers else float(n)
    if found["u"].lower().startswith(("h",)):
        minutes *= 60
    title = re.sub(r"^(?:remind me\s+)?(?:that\s+i\s+(?:had|have|need)\s+to\s+|to\s+)", "", found["title"], flags=re.I).strip()
    if re.search(rf"\b(?:and\s+)?{amount}\s*(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|days?)\b", title, re.I):
        raise ValueError("For a combined duration, enter the total minutes in When, such as 90 minutes.")
    return minutes, title


def relative_target(minutes):
    minutes = float(minutes)
    if not math.isfinite(minutes) or not 0.1 <= minutes <= 525600:
        raise ValueError("Choose a delay from 6 seconds to 1 year.")
    return datetime.now().astimezone() + timedelta(minutes=minutes)


def create(message, when=None, destination=None, *, delay_minutes=None):
    message = str(message).strip()
    inferred = relative_text(message)
    if inferred:
        if delay_minutes is not None and float(delay_minutes) != inferred[0]:
            raise ValueError("The message and delay specify different times. Choose one reminder time.")
        delay_minutes, message = inferred
    if not message or len(message) > 2000:
        raise ValueError("Enter a reminder between 1 and 2,000 characters.")
    if when is None and delay_minutes is None:
        raise ValueError("Choose a delay or an exact date and time.")
    target = _target(relative_target(delay_minutes) if delay_minutes is not None else when)
    destination = destination or _default_destination()
    if destination not in ("desktop", "calendar", "both"):
        raise ValueError("Choose Desktop, Google Calendar, or Both.")
    with _LOCK:
        for existing in list_reminders():
            if (existing["state"] == "upcoming" and existing["message"] == message
                    and existing["timestamp"] == target.timestamp() and existing["destination"] == destination):
                return existing
        rid = uuid.uuid4().hex
        row = dict(id=rid, message=message, when=target.isoformat(), timezone=str(target.tzinfo),
                   timestamp=target.timestamp(), destination=destination, state="upcoming", revision=1,
                   task_name="CROCKSReminder_" + rid, event_id="crocks" + rid,
                   desktop_status="pending" if destination != "calendar" else "off",
                   calendar_status="pending" if destination != "desktop" else "off",
                   routine_id="", fired_at=None, created_at=time.time(), calendar_ever_synced=False)
        _save(row)
        return _reconcile(row)


def _remove_voice(row):
    if not row.get("routine_id"):
        return
    from core.routines import desktop
    engine = desktop.engine()
    if engine is not None:
        engine.remove(row["routine_id"])
        row["routine_id"] = ""


def _voice(row):
    from core.routines import desktop
    engine = desktop.engine()
    if engine is None:
        return
    _remove_voice(row)
    routine = engine.add(name=row["message"][:60], kind="say", text=row["message"],
        trigger={"type": "time", "rule": {"type": "once", "at_ts": row["timestamp"]}},
        source="reminder", options={"managed_reminder": row["id"], "revision": row["revision"]})
    row["routine_id"] = routine["id"]


def voice_allowed(rid, revision):
    try:
        row = get(rid)
        return row["state"] == "upcoming" and row["revision"] == revision
    except Exception:
        return False


def _install_desktop(row):
    from actions import reminder as legacy
    if legacy._get_os() != "windows":
        raise RuntimeError("Managed desktop reminders currently require Windows.")
    path = legacy._write_notify_script(row["task_name"], row["message"], "windows")
    # The standalone guard works without CROCKS or Python packages running.
    # Old scheduled copies cannot fire after a cancellation or reschedule.
    guard = f'''import sqlite3, json, time, sys
from contextlib import closing
with closing(sqlite3.connect({str(db_path())!r}, timeout=10)) as db, db:
    db.execute("BEGIN IMMEDIATE")
    found = db.execute("SELECT record FROM reminders WHERE id=?", ({row['id']!r},)).fetchone()
    item = json.loads(found[0]) if found else {{}}
    if (item.get("state") != "upcoming" or item.get("revision") != {row['revision']!r}
            or item.get("fired_at") or item.get("timestamp", float("inf")) > time.time() + 1):
        sys.exit(0)
    item["fired_at"] = time.time()
    db.execute("UPDATE reminders SET record=? WHERE id=?", (json.dumps(item), {row['id']!r}))
'''
    # Do not let an old running revision unlink the script for a newer one.
    body = path.read_text(encoding="utf-8").split("# Self-delete after firing")[0]
    path.write_text(guard + body, encoding="utf-8")
    target = datetime.fromtimestamp(row["timestamp"])
    job = legacy._schedule_windows(target, row["task_name"], path, row["message"])
    if not job:
        raise RuntimeError("Windows could not register the reminder. Use Retry sync.")
    row["desktop_status"] = "scheduled"
    row["desktop_detail"] = "Desktop alert scheduled."
    try:
        _voice(row)
    except Exception as exc:
        row["desktop_detail"] += f" Spoken copy unavailable ({type(exc).__name__})."


def _cancel_desktop(row):
    import subprocess
    from actions import reminder as legacy
    # The saved cancelled state already prevents any old script from displaying.
    result = subprocess.run(["schtasks", "/Delete", "/TN", row["task_name"], "/F"],
                            capture_output=True, text=True, timeout=15, **legacy._CNW)
    if result.returncode:
        check = subprocess.run(["schtasks", "/Query", "/TN", row["task_name"]],
                               capture_output=True, text=True, timeout=15, **legacy._CNW)
        if check.returncode == 0:
            raise RuntimeError("Alert disabled; Windows task cleanup is pending.")
    path = legacy._scripts_dir() / (row["task_name"] + ".py")
    path.unlink(missing_ok=True)
    _remove_voice(row)
    row["desktop_status"] = "removed"
    row["desktop_detail"] = "Desktop alert cancelled."


def _reconcile(row):
    active = row["state"] == "upcoming"
    if row["destination"] != "calendar":
        try:
            if active and row["desktop_status"] != "scheduled":
                if row["timestamp"] <= time.time():
                    row["desktop_detail"] = "Time has passed. Snooze or reschedule this reminder."
                else:
                    _install_desktop(row)
            elif not active and row["desktop_status"] != "removed":
                _cancel_desktop(row)
        except Exception as exc:
            row["desktop_status"] = "pending"
            row["desktop_detail"] = str(exc)
        _save(row)
    if row["destination"] != "desktop":
        from core.calendar_reminders import sync_record
        row["calendar_status"], row["calendar_detail"] = sync_record(row, persist=_save)
        if row["calendar_status"] == "synced":
            row["calendar_ever_synced"] = True
        _save(row)
    return row


def change(rid, *, message=None, when=None, delay_minutes=None):
    with _LOCK:
        row = get(rid)
        if row["state"] != "upcoming":
            raise ValueError("Completed or cancelled reminders cannot be edited. Create a new reminder.")
        target = _target(relative_target(delay_minutes) if delay_minutes is not None
                         else when if when is not None else row["when"])
        text = row["message"] if message is None else str(message).strip()
        if not text or len(text) > 2000:
            raise ValueError("Enter a reminder between 1 and 2,000 characters.")
        row.update(message=text, when=target.isoformat(), timezone=str(target.tzinfo), timestamp=target.timestamp(),
                   revision=row["revision"] + 1, fired_at=None)
        if row["destination"] != "calendar":
            row["desktop_status"] = "pending"
        if row["destination"] != "desktop":
            row["calendar_status"] = "pending"
        _save(row)
        return _reconcile(row)


def finish(rid, state="cancelled"):
    if state not in ("cancelled", "completed"):
        raise ValueError("Invalid reminder state.")
    with _LOCK:
        row = get(rid)
        row["state"] = state
        row["revision"] += 1
        _save(row)
        return _reconcile(row)


def snooze(rid, minutes=10):
    minutes = int(minutes)
    if not 1 <= minutes <= 10080:
        raise ValueError("Choose a snooze between 1 minute and 7 days.")
    return change(rid, when=datetime.now().astimezone() + timedelta(minutes=minutes))


def retry(rid):
    with _LOCK:
        return _reconcile(get(rid))


def describe(row):
    when = datetime.fromisoformat(row["when"]).strftime("%d %b %Y, %I:%M %p %Z")
    parts = [f"{row['message']} — {when} ({row['state']}). ID: {row['id']}."]
    if row["destination"] != "calendar":
        parts.append(row.get("desktop_detail", "Desktop: " + row["desktop_status"]))
    if row["destination"] != "desktop":
        parts.append(row.get("calendar_detail", "Calendar: " + row["calendar_status"]))
    return " ".join(parts)
