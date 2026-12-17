"""core/appdata.py — Writable per-user data directory & start-at-login helpers.

When running from source, `user_data_dir()` stays inside the project folder so
development keeps using existing `config/`, `memory/`, and `cloud_state/`.
When packaged (`sys.frozen` — Windows `.exe` or macOS `.app`), it stores user
data inside the OS-standard writable location so installed apps never fail on
read-only bundle directories.
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

APP_DIR_NAME = "ScreenTime"
WIN_RUN_NAME = "ScreenTimeApp"
MAC_PLIST_LABEL = "com.screentime.app"


def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Return writable data root for Screen Time config, daily logs, and state."""
    if not getattr(sys, "frozen", False):
        return project_root()
    sys_name = platform.system()
    if sys_name == "Windows":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / APP_DIR_NAME
    if sys_name == "Darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / APP_DIR_NAME


def apply_standalone_paths() -> Path:
    """Redirect config_manager, daily_log, and cloud_sync paths when packaged."""
    root = user_data_dir()
    if not getattr(sys, "frozen", False):
        return root
    from memory import config_manager, daily_log
    from cloud_sync import sync_client

    root.mkdir(parents=True, exist_ok=True)
    config_manager.BASE_DIR = root
    config_manager.CONFIG_DIR = root / "config"
    config_manager.CONFIG_FILE = root / "config" / "api_keys.json"
    daily_log.BASE_DIR = root
    daily_log.DAILY_DIR = root / "memory" / "daily"
    sync_client._STATE_FILE = root / "cloud_state" / "cloud_sync_state.json"
    return root


def _launch_argv(entry_script: Path | None = None) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--background"]
    script = entry_script or (project_root() / "screentime_app.py")
    if platform.system() == "Windows":
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        exe = pythonw if pythonw.exists() else Path(sys.executable)
    else:
        exe = Path(sys.executable)
    return [str(exe), str(script), "--background"]


def is_autostart_enabled() -> bool:
    """Check whether silent background start-at-login is currently enabled."""
    sys_name = platform.system()
    try:
        if sys_name == "Windows":
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_READ,
            )
            try:
                winreg.QueryValueEx(key, WIN_RUN_NAME)
                return True
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        if sys_name == "Darwin":
            return (Path.home() / "Library" / "LaunchAgents" / f"{MAC_PLIST_LABEL}.plist").exists()
        return (Path.home() / ".config" / "autostart" / "screentime.desktop").exists()
    except Exception:
        return False


def set_autostart(enabled: bool, entry_script: Path | None = None) -> tuple[bool, str]:
    """Enable or disable silent start-at-login on Windows, macOS, or Linux."""
    sys_name = platform.system()
    argv = _launch_argv(entry_script)
    try:
        if sys_name == "Windows":
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
            try:
                if enabled:
                    winreg.SetValueEx(key, WIN_RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(argv))
                else:
                    try:
                        winreg.DeleteValue(key, WIN_RUN_NAME)
                    except FileNotFoundError:
                        pass
            finally:
                winreg.CloseKey(key)
            return True, ("Start with Windows enabled." if enabled else "Start with Windows disabled.")

        if sys_name == "Darwin":
            plist_dir = Path.home() / "Library" / "LaunchAgents"
            plist = plist_dir / f"{MAC_PLIST_LABEL}.plist"
            if not enabled:
                plist.unlink(missing_ok=True)
                return True, "Start at login disabled."
            plist_dir.mkdir(parents=True, exist_ok=True)
            args_xml = "\n".join(f"        <string>{a}</string>" for a in argv)
            plist.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0"><dict>\n'
                f'    <key>Label</key><string>{MAC_PLIST_LABEL}</string>\n'
                '    <key>ProgramArguments</key>\n'
                '    <array>\n'
                f'{args_xml}\n'
                '    </array>\n'
                '    <key>RunAtLoad</key><true/>\n'
                '</dict></plist>\n',
                encoding="utf-8",
            )
            return True, "Start at login enabled."

        desk_dir = Path.home() / ".config" / "autostart"
        desk = desk_dir / "screentime.desktop"
        if not enabled:
            desk.unlink(missing_ok=True)
            return True, "Start at login disabled."
        desk_dir.mkdir(parents=True, exist_ok=True)
        desk.write_text(
            "[Desktop Entry]\n"
            "Name=Screen Time\n"
            f"Exec={subprocess.list2cmdline(argv)}\n"
            "Type=Application\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
        return True, "Start at login enabled."
    except Exception as exc:
        return False, f"Could not update start at login: {exc}"
