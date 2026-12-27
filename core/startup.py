"""Launch arguments shared by source installs and packaged desktop builds."""
import subprocess
import sys
from pathlib import Path

from core.paths import is_compiled, resource


def startup_argv() -> list[str]:
    if is_compiled():
        return [sys.executable, "--background"]
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return [str(pythonw if pythonw.exists() else sys.executable),
            str(resource("main.py")), "--background"]


def windows_command() -> str:
    return subprocess.list2cmdline(startup_argv())
