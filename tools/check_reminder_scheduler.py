"""Disposable Windows scheduler check. No popup, Calendar event, or real reminder."""
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from actions import reminder

task = "CROCKSReminder_Check_" + uuid.uuid4().hex
registered = False
with tempfile.TemporaryDirectory(prefix="crocks-reminder-check-") as directory:
    root = Path(directory)
    marker = root / "executed.txt"
    script = root / "check.py"
    script.write_text("from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('ok')\n", encoding="utf-8")
    try:
        with patch.object(reminder, "_scripts_dir", return_value=root):
            result = reminder._schedule_windows(datetime.now() + timedelta(days=1), task, script, "check")
        if not result:
            raise RuntimeError("Scheduler registration failed")
        registered = True
        query = subprocess.run(["schtasks", "/Query", "/TN", task, "/XML"], capture_output=True, **reminder._CNW)
        if query.returncode:
            raise RuntimeError("Registered task could not be read back")
        run = subprocess.run(["schtasks", "/Run", "/TN", task], capture_output=True, **reminder._CNW)
        if run.returncode:
            raise RuntimeError("Could not run disposable scheduler task")
        for _ in range(40):
            if marker.exists():
                break
            time.sleep(.25)
        if not marker.exists():
            raise RuntimeError("Scheduled Python did not create the verification marker")
        print("PASS: Windows task registered, read back and executed without CROCKS.")
    finally:
        if registered:
            deleted = subprocess.run(["schtasks", "/Delete", "/TN", task, "/F"], capture_output=True, **reminder._CNW)
            if deleted.returncode:
                raise RuntimeError("Cleanup failed for disposable task " + task)
            print("PASS: Disposable Windows task removed.")
