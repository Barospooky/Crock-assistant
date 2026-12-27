"""Optional one-way Google Calendar copy of new timed reminders."""
import json
from datetime import timedelta
from pathlib import Path
from threading import RLock
import uuid

import requests
from core import secretstore
from memory.config_manager import get_plugin_config

_SCOPE = ["https://www.googleapis.com/auth/calendar.events.owned"]
_TOKEN = Path.home() / ".jarvis" / "calendar.oauth"
_LOCK = RLock()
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
        from core.paths import resource
        path = resource("config", "google_calendar_client.json")
    if not path.is_file():
        return False, "Google sign-in is not configured for this build. In Advanced setup, select a Google Desktop OAuth client JSON file."
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(path), _SCOPE)
        creds = flow.run_local_server(port=0, timeout_seconds=180, prompt="consent")
        if not creds.refresh_token:
            return False, "Google did not grant offline access. Reconnect."
        with _LOCK:
            _store(creds)
            _TOKEN.with_suffix(".connection").write_text(uuid.uuid4().hex, encoding="ascii")
        return True, "Google connected. Choose Desktop + Google Calendar when creating a reminder, or enable automatic copying and Save."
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


def _headers():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    with _LOCK:
        if not _TOKEN.exists():
            raise RuntimeError("Connect Google Calendar first")
        raw = secretstore.reveal(_TOKEN.read_text(encoding="utf8"), "calendar.oauth", cache=False)
        creds = Credentials.from_authorized_user_info(json.loads(raw), _SCOPE)
        if not creds.valid:
            creds.refresh(Request())
            _store(creds)
    return {"Authorization": "Bearer " + creds.token}


def connection_status(values=None):
    if not _TOKEN.exists():
        return False, "Not connected. Click Connect Google Calendar."
    try:
        response = requests.get(_URL, headers=_headers(), params={"maxResults": 1}, timeout=10)
        if response.ok:
            return True, "Connected to Google Calendar. New reminders can use your primary calendar."
        return False, f"Google access needs attention (HTTP {response.status_code}). Reconnect Google Calendar."
    except Exception as exc:
        return False, f"Could not check Google Calendar ({type(exc).__name__}). Check your connection or reconnect."


def _connection_identity():
    path = _TOKEN.with_suffix(".connection")
    if not path.exists():
        path.write_text(uuid.uuid4().hex, encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def sync_record(record, persist=None):
    """Reconcile one owned event. A stable event ID makes uncertain retries safe."""
    from datetime import datetime
    event_id = record["event_id"]
    url = _URL + "/" + event_id
    deleting = record["state"] in ("cancelled", "completed")
    try:
        with _LOCK:
            headers = _headers()
            connection = _connection_identity()
        previous_connection = record.get("calendar_connection")
        if not previous_connection:
            record["calendar_connection"] = connection
            if persist:
                persist(record)
        response = requests.get(url, headers=headers, timeout=10)
        missing = response.status_code in (404, 410)
        if missing and previous_connection and previous_connection != connection:
            return "pending", "Google connection changed and the linked event is not in this account. No Calendar changes made."
        if deleting and missing:
            return "removed", "Calendar copy removed."
        if missing and record.get("calendar_ever_synced"):
            return "pending", "Linked event was not found. Check the connected Google account; no replacement was created."
        start = datetime.fromisoformat(record["when"])
        body = {"summary": record["message"], "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": (start + timedelta(minutes=5)).isoformat()},
                "transparency": "transparent",
                "extendedProperties": {"private": {"crocksReminder": record["id"]}},
                "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]}}
        if missing:
            response = requests.post(_URL, headers=headers, json={"id": event_id, **body}, timeout=10)
            if response.status_code == 409:
                response = requests.get(url, headers=headers, timeout=10)
            elif response.ok and response.json().get("id") == event_id:
                return "synced", "Google Calendar synced."
            else:
                return "pending", f"Calendar sync pending (HTTP {response.status_code}). Retry sync; do not create another reminder."
        if not response.ok:
            return "pending", f"Calendar sync pending (HTTP {response.status_code}). Check connection and retry."
        event = response.json()
        if event.get("extendedProperties", {}).get("private", {}).get("crocksReminder") != record["id"]:
            return "pending", "Calendar event ownership could not be verified. Nothing changed in Google."
        record["calendar_connection"] = connection
        if persist:
            persist(record)
        if event.get("etag"):
            headers = {**headers, "If-Match": event["etag"]}
        if deleting:
            result = requests.delete(url, headers=headers, timeout=10)
            if result.ok or result.status_code in (404, 410):
                return "removed", "Calendar copy removed."
        else:
            result = requests.patch(url, headers=headers, json=body, timeout=10)
            if result.ok and result.json().get("id") == event_id:
                return "synced", "Google Calendar synced."
        return "pending", f"Calendar change pending (HTTP {result.status_code}). Retry sync."
    except Exception as exc:
        return "pending", f"Calendar sync pending ({type(exc).__name__}). Check connection and retry sync."


SETTINGS = {
    "namespace": "calendar_reminders", "title": "GOOGLE CALENDAR",
    "fields": [
        {"key": "advanced", "type": "toggle", "label": "Advanced Google setup (developers)", "default": False},
        {"key": "client_file", "type": "text", "label": "Google Desktop OAuth client JSON file", "default": ""},
        {"key": "enabled", "type": "toggle", "label": "Add reminders to my Google Calendar", "default": False},
        {"key": "task_alerts", "type": "toggle", "label": "Automatically remind me about WhatsApp tasks with clear deadlines", "default": False},
    ],
    "actions": [{"label": "CONNECT GOOGLE CALENDAR", "run": connect},
                {"label": "CHECK CONNECTION", "run": connection_status}],
}
