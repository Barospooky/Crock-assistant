"""Shared, cheap speech/input gate. Tracking and task execution are independent."""
from threading import Event

from memory.config_manager import get_focus_mode, save_focus_mode

_enabled = Event()
if get_focus_mode():
    _enabled.set()


def enabled() -> bool:
    return _enabled.is_set()


def set_enabled(value: bool) -> None:
    save_focus_mode(value)
    if value:
        _enabled.set()
    else:
        _enabled.clear()

