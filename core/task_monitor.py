"""Opt-in WhatsApp task polling. Persist fingerprints, never transcripts."""
import hashlib
import threading
import json
from datetime import datetime
from memory.config_manager import BASE_DIR, get_plugin_config, get_plugin_enabled

_reset = threading.Event()
_FILE = BASE_DIR / "memory" / "whatsapp-monitor.json"
_status = "Off. Desktop checks the open chat. Web opens named chats and may mark them read."


def reset_after_review():
    _reset.set()


def status():
    return _status


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _save(data):
    _FILE.parent.mkdir(exist_ok=True, parents=True)
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf8")
    tmp.replace(_FILE)


def _settings():
    cfg = get_plugin_config("whatsapp_tools")
    mode = cfg.get("mode", "auto")
    if (not cfg.get("monitor_tasks") or mode == "cloud_api"
            or not all(get_plugin_enabled(k) for k in ("whatsapp_tools", "notion"))):
        return None
    names = tuple(dict.fromkeys(x.strip() for x in cfg.get("task_contacts", "").split(",") if x.strip()))
    try:
        interval = max(10, min(3600, int(cfg.get("poll_seconds") or 60)))
    except (TypeError, ValueError):
        interval = 60
    return mode, names, interval


def _check(wa, settings, name, stop):
    mode, _, _ = settings
    key = _hash(mode + "|" + name.casefold())
    data = json.loads(_FILE.read_text(encoding="utf8")) if _FILE.exists() else {}
    previous = data.get(key, {})
    if previous.get("pending"):
        return "Save unconfirmed. Check Notion before resuming.", True
    if mode == "web":
        ok, messages, _ = wa._read_web_chat(name, 50)
    else:
        ok, messages, _ = wa._read_desktop_chat(name, 50, current_only=True)
        if mode == "auto" and not ok:
            ok, messages, _ = wa._open_tab_data(name, 50, chat=True)
        if mode == "auto" and not ok and wa._auto_web_available():
            ok, messages, _ = wa._read_web_chat(name, 50)
            if not ok:
                return "Select this chat in Chrome or Desktop. Link Web for unattended access.", False
    if not ok or not messages:
        return ("Check WhatsApp Web login and exact chat name." if mode == "web"
                else "Select this chat in Desktop or the active WhatsApp Web tab." if mode == "auto" else "Select this chat in Desktop."), False
    if stop.is_set() or _reset.is_set() or settings != _settings():
        return "Settings changed.", False
    ids = [_hash(m) for m in messages]
    seen = previous.get("seen", [])
    def commit():
        data[key] = {"seen": list(dict.fromkeys(seen + ids))[-500:]}
        _save(data)
    if not seen:
        commit()
        return "Monitoring started. Older messages skipped.", False
    anchor = max((i for i, fingerprint in enumerate(ids) if fingerprint in seen), default=-1)
    if anchor < 0:
        return "History changed. Review this chat manually and reset monitoring.", True
    fresh = [m for m, fingerprint in zip(messages[anchor+1:], ids[anchor+1:]) if fingerprint not in seen]
    if not fresh:
        return "Up to date.", False
    records = []
    body = wa._task_note(name, fresh, "New pending tasks assigned to me, tasks I delegated, team assignments and follow-ups", records)
    if body is None:
        return "Analysis unavailable. Will retry.", False
    if stop.is_set() or _reset.is_set() or settings != _settings():
        return "Settings changed.", False
    if not body:
        commit()
        return "No new tasks.", False
    # Mark before writing so an interrupted or uncertain save cannot create duplicates.
    data[key] = {"seen": seen, "pending": True}
    _save(data)
    saved, detail = wa._export_tasks(name, body, records)
    if not saved:
        return "Check Notion and reset monitoring after review.", True
    commit()
    return f"{len(records)} task(s) saved. {detail}", True


def monitor(stop, player):
    global _status
    from plugins import whatsapp_tools as wa
    last = None
    remaining = 0
    reported = {}
    while not stop.is_set():
        try:
            settings = _settings()
            if _reset.is_set() and settings and settings[1]:
                _reset.clear()
                data = json.loads(_FILE.read_text(encoding="utf8")) if _FILE.exists() else {}
                for name in settings[1]:
                    data.pop(_hash(settings[0] + "|" + name.casefold()), None)
                _save(data)
                remaining = 0
                reported.clear()
            if settings != last:
                remaining = 0
                last = settings
            if not settings:
                _status = "Off. Desktop checks the open chat. Web opens named chats and may mark them read."
            elif not settings[1]:
                _status = "Enter an exact chat name and save."
            elif remaining <= 0:
                results = []
                for name in settings[1]:
                    if stop.is_set() or _reset.is_set() or settings != _settings():
                        break
                    _status = "Checking " + name
                    message, notify = _check(wa, settings, name, stop)
                    results.append(name + " - " + message.split("https://")[0][:90])
                    if notify and reported.get(name) != message:
                        player.write_log("SYS: " + name + " - " + message)
                    reported[name] = message
                _status = datetime.now().strftime("%H:%M") + " | " + " / ".join(results)
                remaining = settings[2]
        except Exception as exc:
            _status = f"Task check failed ({type(exc).__name__}). Retrying in one minute."
            remaining = settings[2]
        stop.wait(2)
        remaining -= 2
