"""Optional one-way Google Calendar copy of new timed reminders."""
import json
from datetime import timedelta
from pathlib import Path
from threading import Lock

import requests
from core import secretstore
from memory.config_manager import get_plugin_config

_SCOPE = ["https://www.googleapis.com/auth/calendar.events.owned"]
_TOKEN = Path.home() / ".jarvis" / "calendar.oauth"
_LOCK = Lock()
_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def _store(creds):
    encrypted = secretstore.protect(creds.to_json(), "calendar.oauth")
    if not secretstore.is_protected(encrypted):
        raise RuntimeError("Cannot protect calendar credentials")
    _TOKEN.parent.mkdir(exist_ok=True, parents=True)
    tmp = _TOKEN.with_suffix(".tmp")
    tmp.write_text(encrypted, encoding="utf8")
    tmp.replace(_TOKEN)


def connect(values):
    path = Path(str(values.get("client_file") or "").strip().strip('"')).expanduser()
    if not path.is_file():
        return False, "Enter the path to your Google Desktop OAuth client JSON file."
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(path), _SCOPE)
        creds = flow.run_local_server(port=0, timeout_seconds=180, prompt="consent")
        if not creds.refresh_token:
            return False, "Google did not grant offline access. Reconnect."
        with _LOCK:
            _store(creds)
        return True, "Google authorized. Turn on copying and save to sync new reminders."
    except Exception as exc:
        return False, f"Calendar authorization failed ({type(exc).__name__}). Check the Desktop OAuth file."


def mirror(message, target):
    if not get_plugin_config("calendar_reminders").get("enabled"):
        return ""
    if not _TOKEN.exists():
        return " Calendar copy skipped. Connect Google in Integrations."
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        with _LOCK:
            raw = secretstore.reveal(_TOKEN.read_text(encoding="utf8"), "calendar.oauth", cache=False)
            creds = Credentials.from_authorized_user_info(json.loads(raw), _SCOPE)
            if not creds.valid:
                creds.refresh(Request())
                _store(creds)
        start = target.astimezone()
        body = {"summary": message, "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": (start + timedelta(minutes=5)).isoformat()},
                "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]}}
        response = requests.post(_URL, headers={"Authorization": "Bearer " + creds.token},
                                 json=body, timeout=10)
        if response.ok and response.json().get("id"):
            return " Added to Google Calendar with an alert at the start."
        return f" Calendar copy unconfirmed (HTTP {response.status_code}). Check Calendar access."
    except Exception as exc:
        return f" Calendar copy unconfirmed ({type(exc).__name__}). Check Google Calendar before retrying."


SETTINGS = {
    "namespace": "calendar_reminders", "title": "GOOGLE CALENDAR",
    "fields": [
        {"key": "client_file", "type": "text", "label": "Desktop OAuth client JSON file path", "default": ""},
        {"key": "enabled", "type": "toggle", "label": "Copy new timed reminders to my primary calendar", "default": False},
        {"key": "task_alerts", "type": "toggle", "label": "Also add WhatsApp deadlines saved to Notion (YYYY-MM-DD HH:MM)", "default": False},
    ],
    "actions": [{"label": "CONNECT GOOGLE", "run": connect}],
}
