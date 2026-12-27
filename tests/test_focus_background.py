"""Offline checks: no real microphone, network, messages or scheduled tasks."""
import ast
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import focus, startup
from memory import config_manager as config


def live_method(name, **extra):
    path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "JarvisLive")
    node = next(n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    namespace = {"focus": focus, "asyncio": asyncio, "print": Mock(), "record_daily_event": Mock(), **extra}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


class FocusTests(unittest.TestCase):
    def test_settings_preserve_existing_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "api_keys.json"
            path.write_text(json.dumps({"gemini_api_key": "test-only", "morning_brief_enabled": True}))
            with patch.object(config, "CONFIG_DIR", root), patch.object(config, "CONFIG_FILE", path):
                config.save_focus_mode(True)
                config.save_run_in_background(True)
                self.assertTrue(config.get_focus_mode())
                self.assertTrue(config.get_run_in_background())
                config.save_focus_mode(False)
                result = json.loads(path.read_text())
            self.assertEqual(result["gemini_api_key"], "test-only")
            self.assertTrue(result["morning_brief_enabled"])
            self.assertFalse(result["focus_mode"])

    def test_focus_does_not_stream_microphone(self):
        q = asyncio.Queue(maxsize=1)
        with patch.object(focus, "enabled", return_value=True):
            live_method("_enqueue_mic_audio")(SimpleNamespace(out_queue=q), q, b"microphone")
        self.assertTrue(q.empty())

    def test_background_speech_not_sent(self):
        owner = SimpleNamespace(ui=Mock(), session=Mock(), _loop=Mock())
        with patch.object(focus, "enabled", return_value=True):
            live_method("plugin_say")(owner, "Tell the user a task is complete")
            live_method("_routine_builtin")(owner, "briefing", {})
        owner.session.send_client_content.assert_not_called()
        owner.ui.write_log.assert_called_once()

    def test_reminder_popup_without_duplicate_os_popup(self):
        owner = SimpleNamespace(ui=Mock(), plugin_say=Mock(), _routines=Mock())
        say = live_method("_routine_say")
        with patch.object(focus, "enabled", return_value=True):
            owner._routines.firing.return_value = {"source": "reminder"}
            say(owner, "Study")
            owner.ui.show_notification.assert_not_called()
            owner._routines.firing.return_value = {"source": "user"}
            say(owner, "Take a break")
            owner.ui.show_notification.assert_called_once_with("CROCKS Reminder", "Take a break")
            owner.plugin_say.assert_not_called()
        with patch.object(focus, "enabled", return_value=False):
            say(owner, "Normal reminder")
            owner.plugin_say.assert_called_once()

    def test_due_reminders_ready_without_ai_in_focus(self):
        with patch.object(focus, "enabled", return_value=True):
            self.assertTrue(live_method("_routine_ready")(SimpleNamespace()))

    def test_startup_handles_source_and_packaged_install(self):
        with patch.object(startup, "is_compiled", return_value=True), patch.object(startup.sys, "executable", r"C:\Program Files\CROCKS\CROCKS.exe"):
            self.assertEqual(startup.startup_argv(), [sys.executable, "--background"])
            self.assertTrue(startup.windows_command().startswith('"C:\\Program Files'))
        with patch.object(startup, "is_compiled", return_value=False):
            args = startup.startup_argv()
            self.assertTrue(args[-2].endswith("main.py"))
            self.assertEqual(args[-1], "--background")

    def test_scheduled_tasks_still_start_in_focus(self):
        from core.routines.engine import RoutineEngine
        host = SimpleNamespace(ready=lambda: True, idle_seconds=lambda: 100,
                               start_task=Mock(), log=Mock())
        with tempfile.TemporaryDirectory() as tmp, patch.object(focus, "enabled", return_value=True):
            engine = RoutineEngine(Path(tmp) / "routines.json", host, clock=lambda: 1700000000,
                                   autostart=False)
            engine.add("Research", "task", text="Research the topic", agent="researcher", deliver="panel",
                       trigger={"type": "time", "rule": {"type": "once", "at_ts": 1700000000}},
                       next_ts=1699999999)
            engine.tick()
            host.start_task.assert_called_once_with("Research the topic", "researcher", 10, "panel")

    def test_scheduled_popup_reads_focus_when_it_fires(self):
        from actions import reminder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            popup = Mock()
            fake_ctypes = SimpleNamespace(windll=SimpleNamespace(user32=SimpleNamespace(MessageBoxW=popup)))
            for quiet in (False, True):
                (root / "config" / "api_keys.json").write_text(json.dumps({"focus_mode": quiet}))
                with patch.object(reminder, "_base_dir", return_value=root), patch.object(reminder, "_scripts_dir", return_value=root):
                    path = reminder._write_notify_script("test_reminder", "Test only", "windows")
                with patch.dict(sys.modules, {"ctypes": fake_ctypes}):
                    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), {"__file__": str(path)})
                self.assertEqual(bool(popup.call_args.args[3] & 0x40), not quiet)
                self.assertEqual(popup.call_args.args[1], "Test only")
                self.assertFalse(path.exists())


class AudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_audio_is_silent_in_focus_and_unchanged_when_off(self):
        for quiet in (True, False):
            delivered = asyncio.Event()
            async def receive():
                yield SimpleNamespace(data=b"a" * 3000, server_content=None, tool_call=None)
                delivered.set()
                await asyncio.Event().wait()
            owner = SimpleNamespace(session=SimpleNamespace(receive=receive),
                                    _clear_stall=Mock(), _interrupted=False,
                                    _turn_done_event=asyncio.Event(), audio_in_queue=asyncio.Queue())
            with patch.object(focus, "enabled", return_value=quiet):
                task = asyncio.create_task(live_method("_receive_audio")(owner))
                try:
                    await asyncio.wait_for(delivered.wait(), 2)
                    self.assertEqual(owner.audio_in_queue.qsize(), 0 if quiet else 2)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task


class TrayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_close_hides_restore_and_explicit_quit(self):
        from PyQt6.QtWidgets import QWidget
        from gui.background import BackgroundController
        window = QWidget()
        with patch("gui.background.get_run_in_background", return_value=True), \
             patch("gui.background.QSystemTrayIcon.isSystemTrayAvailable", return_value=True), \
             patch("gui.background.QSystemTrayIcon.show"):
            controller = BackgroundController(window, Mock(), Mock())
            window.show()
            window.close()
            self.assertFalse(window.isVisible())
            self.assertFalse(controller.quitting)
            controller.show_window()
            self.assertTrue(window.isVisible())
            with patch.object(self.app, "quit") as quit_app:
                controller.quit()
                quit_app.assert_called_once()
                self.assertTrue(controller.quitting)
        window.deleteLater()

    def test_no_tray_does_not_trap_user_and_popup_does_not_quit_app(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QCloseEvent
        from PyQt6.QtWidgets import QWidget
        from gui.background import BackgroundController
        window = QWidget()
        with patch("gui.background.get_run_in_background", return_value=True), \
             patch("gui.background.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            controller = BackgroundController(window, Mock(), Mock())
            self.assertFalse(controller.eventFilter(window, QCloseEvent()))
            controller.notify("Reminder", "Plain <text>")
            popup = controller.notifications[0]
            self.assertFalse(popup.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))
            self.assertTrue(popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
            popup.accept()
            self.assertFalse(controller.notifications)
        window.deleteLater()


if __name__ == "__main__":
    unittest.main()
