"""cloud_sync/sync_client.py — Optional read-only cloud mirror for phone view.

Reads `cloud_sync_url` and `cloud_sync_secret` from `config/api_keys.json`
via `memory.config_manager.load_api_keys()`. When either setting is missing,
`start_cloud_sync()` returns immediately with zero threads or network calls.

Uploads ONLY screen-time fields (date, totals, app_usage, category_usage) so
your phone can view the dashboard from any network even when the laptop is off.
Never raises into the caller and never alters local tracking logic.
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from memory import daily_log
from memory.config_manager import BASE_DIR, load_api_keys

_STATE_FILE = BASE_DIR / "cloud_state" / "cloud_sync_state.json"
_DEFAULT_INTERVAL_SECS = 300  # 5 min (~192 writes/day for 16h, well below 1,000/day free cap)
_MIN_INTERVAL_SECS = 60
_MAX_INTERVAL_SECS = 3600
_BACKFILL_DAYS = 30

_lock = threading.RLock()
_started = False


def _read_settings() -> tuple[str, str, int]:
    """Return (url, secret, interval_secs). Empty url/secret disables sync."""
    try:
        cfg = load_api_keys() or {}
    except Exception:
        return "", "", _DEFAULT_INTERVAL_SECS
    url = str(cfg.get("cloud_sync_url") or "").strip().rstrip("/")
    secret = str(cfg.get("cloud_sync_secret") or "").strip()
    raw_interval = cfg.get("cloud_sync_interval_secs", _DEFAULT_INTERVAL_SECS)
    try:
        interval = int(raw_interval)
    except (TypeError, ValueError):
        interval = _DEFAULT_INTERVAL_SECS
    interval = max(_MIN_INTERVAL_SECS, min(_MAX_INTERVAL_SECS, interval))
    if not url.startswith(("https://", "http://")):
        return "", "", interval
    return url, secret, interval


def _load_state() -> dict:
    try:
        if _STATE_FILE.exists():
            data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("hashes", {})
                return data
    except Exception:
        pass
    return {"hashes": {}}


def _save_state(state: dict) -> None:
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        # Keep only last 120 dates in local dedup state
        hashes = state.get("hashes") or {}
        if len(hashes) > 120:
            for k in sorted(hashes)[:-120]:
                hashes.pop(k, None)
        tmp = _STATE_FILE.with_name(_STATE_FILE.name + ".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, _STATE_FILE)
    except Exception:
        pass


def build_payload(day: str | None = None) -> dict:
    """Build strictly screen-time-only JSON payload for `day` (no chats/tasks/keys)."""
    summary = daily_log.get_today_summary(day)
    st = summary.get("stats") or {}
    return {
        "date": str(summary.get("date") or daily_log.resolve_date(day)),
        "synced_at": round(time.time(), 1),
        "stats": {
            "laptop_time": str(st.get("laptop_time") or "0s"),
            "laptop_seconds": round(float(st.get("laptop_seconds") or 0.0), 1),
            "top_app": str(st.get("top_app") or "—"),
        },
        "app_usage": [
            {
                "app": str(a.get("app") or ""),
                "category": str(a.get("category") or "Other"),
                "seconds": round(float(a.get("seconds") or 0.0), 1),
                "duration": str(a.get("duration") or "0s"),
                "pct": round(float(a.get("pct") or 0.0), 1),
            }
            for a in (summary.get("app_usage") or [])
        ],
        "category_usage": [
            {
                "app": str(c.get("app") or "Other"),
                "seconds": round(float(c.get("seconds") or 0.0), 1),
                "duration": str(c.get("duration") or "0s"),
                "pct": round(float(c.get("pct") or 0.0), 1),
            }
            for c in (summary.get("category_usage") or [])
        ],
    }


def _content_hash(payload: dict) -> str:
    """Hash everything except `synced_at` so unchanged days skip redundant uploads."""
    stable = {
        "date": payload.get("date"),
        "stats": payload.get("stats"),
        "app_usage": payload.get("app_usage"),
        "category_usage": payload.get("category_usage"),
    }
    raw = json.dumps(stable, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _post_payload(url: str, secret: str, payload: dict, timeout: float = 10.0) -> bool:
    endpoint = url + "/api/sync"
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {secret}",
            "User-Agent": "CROCKS-CloudSync/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 0) < 300
    except urllib.error.HTTPError as e:
        print(f"[CloudSync] HTTP {e.code} syncing {payload.get('date')}")
        return False
    except Exception as e:
        print(f"[CloudSync] Upload skipped ({type(e).__name__}): {e}")
        return False


def _recent_local_days(limit: int = _BACKFILL_DAYS) -> list[str]:
    if not daily_log.DAILY_DIR.exists():
        return []
    days = []
    for p in sorted(daily_log.DAILY_DIR.glob("????-??-??.json")):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.stem):
            days.append(p.stem)
    return days[-limit:]


def sync_day(day: str, *, force: bool = False, timeout: float = 10.0) -> bool:
    """Upload one day's summary if configured and changed. Never raises."""
    try:
        url, secret, _ = _read_settings()
        if not url or not secret:
            return False
        payload = build_payload(day)
        digest = _content_hash(payload)
        with _lock:
            state = _load_state()
            if not force and state.get("hashes", {}).get(payload["date"]) == digest:
                return True
        ok = _post_payload(url, secret, payload, timeout=timeout)
        if ok:
            with _lock:
                state = _load_state()
                state.setdefault("hashes", {})[payload["date"]] = digest
                state["last_sync_ts"] = round(time.time(), 1)
                _save_state(state)
        return ok
    except Exception as e:
        print(f"[CloudSync] Sync error for {day}: {e}")
        return False


def sync_now(*, timeout: float = 4.0) -> None:
    """Flush local tracker and push today (and yesterday) immediately."""
    try:
        url, secret, _ = _read_settings()
        if not url or not secret:
            return
        daily_log.flush_app_usage()
        today = daily_log.resolve_date()
        sync_day(today, timeout=timeout)
    except Exception as e:
        print(f"[CloudSync] Final sync skipped: {e}")


def _backfill_once() -> None:
    today = daily_log.resolve_date()
    yesterday = daily_log.resolve_date("yesterday")
    for day in _recent_local_days(_BACKFILL_DAYS):
        # Always include today & yesterday; older days upload once via hash check
        if day in (today, yesterday):
            sync_day(day)
        else:
            sync_day(day)
            time.sleep(0.25)  # gentle pacing for KV free tier


def start_cloud_sync() -> bool:
    """Start background sync thread if configured. Returns True if started."""
    global _started
    url, secret, interval = _read_settings()
    if not url or not secret:
        return False
    with _lock:
        if _started:
            return True
        _started = True

    def _loop() -> None:
        wait_secs = interval
        print(f"[CloudSync] Enabled — syncing every {wait_secs}s to {url}")
        try:
            _backfill_once()
        except Exception as e:
            print(f"[CloudSync] Backfill skipped: {e}")
        last_day = daily_log.resolve_date()
        while True:
            time.sleep(wait_secs)
            try:
                cur_url, cur_secret, cur_interval = _read_settings()
                if not cur_url or not cur_secret:
                    continue
                wait_secs = cur_interval
                cur_day = daily_log.resolve_date()
                if cur_day != last_day:
                    # Midnight rollover: make sure yesterday's final total is pushed
                    sync_day(last_day)
                    last_day = cur_day
                sync_day(cur_day)
            except Exception as e:
                print(f"[CloudSync] Loop error: {e}")

    atexit.register(sync_now)
    threading.Thread(target=_loop, daemon=True, name="cloud-sync").start()
    return True
