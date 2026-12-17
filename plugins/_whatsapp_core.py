"""plugins/_whatsapp_core.py — Verified WhatsApp transport used by actions/send_message.py.

Prefixed with '_' so core/plugin_loader.py does not register it as a standalone tool;
actions/send_message.py imports it automatically to send verified WhatsApp messages
through Chrome WhatsApp Web (Playwright) or Windows WhatsApp Desktop (pywinauto) instead
of falling back to unverified blind keystrokes.
"""
from __future__ import annotations

import platform
import time
import hashlib
import threading

_lock = threading.Lock()
_attempts = {}


def dispatch(target, body, mode="auto"):
    """One route per request. Only a Web failure before composing permits fallback."""
    from plugins import whatsapp_tools as wt
    import re
    target, body = target.strip(), body.strip()
    if not target or not body:
        return False, "Choose a contact and enter a message."
    if mode == "cloud_api" and not re.fullmatch(r"[+\d\s\-()]{7,20}", target):
        return False, "Cloud API needs a phone number. Choose Auto to use contact names."
    key = hashlib.sha256((target.casefold() + "\0" + body.casefold()).encode()).digest()
    with _lock:
        now = time.monotonic()
        for old, expires in list(_attempts.items()):
            if expires <= now:
                del _attempts[old]
        if key in _attempts:
            return False, "Duplicate attempt blocked. Check the previous message in WhatsApp."
        _attempts[key] = float("inf")
    try:
        if mode == "cloud_api":
            return wt._send_cloud_api(target, body)
        if mode == "desktop" or (mode == "auto" and wt._find_whatsapp_handles()[0]):
            return wt._send_desktop(target, body)
        if mode not in ("auto", "web"):
            return False, "Select Auto, Desktop or Web in WhatsApp settings."
        if mode == "auto" and platform.system() == "Windows" and not wt._auto_web_available():
            return wt._send_desktop(target, body)
        try:
            return wt._send_web(target, body, allow_fallback=(mode == "auto" and platform.system() == "Windows"))
        except wt._WebUnavailable:
            return wt._send_desktop(target, body)
    finally:
        with _lock:
            _attempts[key] = time.monotonic() + 120


class _VerifiedWhatsAppTransport:
    def send_message_to(self, receiver, message):
        from memory.config_manager import get_plugin_config
        mode = get_plugin_config("whatsapp_tools").get("mode") or "auto"
        return dispatch(receiver, message, mode.strip().lower())


def get() -> tuple[_VerifiedWhatsAppTransport | None, str]:
    return _VerifiedWhatsAppTransport(), ""
