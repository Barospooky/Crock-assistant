"""Offline reminder lifecycle, scheduler guards, Calendar retries and UI checks."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from core import reminders as rm, calendar_reminders as cal
from actions import reminder as action


def response(status=200, body=None):
    return SimpleNamespace(status_code=status, ok=200 <= status < 300, json=lambda: body or {})


class ReminderLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.target = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=2)
        for p in (patch.object(rm, "db_path", return_value=self.root / "reminders.sqlite3"),
                  patch.object(action, "_scripts_dir", return_value=self.root),
                  patch.object(action, "_base_dir", return_value=self.root),
                  patch.object(action, "_schedule_windows", return_value="task"),
                  patch.object(rm, "_voice")):
            p.start()
            self.addCleanup(p.stop)

    def test_duplicate_create_has_one_id_and_one_job(self):
        first = rm.create("A report", self.target, "desktop")
        second = rm.create("A report", self.target, "desktop")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(rm.list_reminders()), 1)
        action._schedule_windows.assert_called_once()

    def test_user_two_minute_sentence_overrides_stale_picker(self):
        row = rm.create("Remind me in 2 mins that i had to call my mom", self.target, "desktop")
        self.assertEqual(row["message"], "call my mom")
        self.assertAlmostEqual(row["timestamp"] - row["created_at"], 120, delta=2)

    def test_relative_duration_variants_and_validation(self):
        self.assertEqual(rm.relative_text("Remind me in two minutes to call mom"), (2, "call mom"))
        self.assertEqual(rm.relative_text("Call mom in 1.5 hours"), (90, "Call mom"))
        with self.assertRaises(ValueError):
            rm.create("Call mom in 2 minutes", destination="desktop", delay_minutes=5)
        with self.assertRaises(ValueError):
            rm.create("Remind me in 1 hour and 30 minutes to call mom", self.target, "desktop")
        for delay in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                rm.create("Call mom", destination="desktop", delay_minutes=delay)

    def test_action_relative_delay_does_not_require_or_guess_clock_time(self):
        result = action.reminder(dict(message="Call mom", delay_minutes=2, destination="desktop"))
        self.assertIn("Desktop alert scheduled", result)
        row = rm.list_reminders()[0]
        self.assertAlmostEqual(row["timestamp"] - row["created_at"], 120, delta=2)

    def test_absolute_time_is_not_changed_for_plain_task_title(self):
        row = rm.create("Call mom", self.target, "desktop")
        self.assertEqual(row["timestamp"], self.target.timestamp())

    def test_calendar_failure_does_not_break_desktop_and_retry_keeps_id(self):
        with patch.object(cal, "sync_record", return_value=("pending", "Offline")):
            first = rm.create("A report", self.target, "both")
        self.assertEqual(first["desktop_status"], "scheduled")
        self.assertEqual(first["calendar_status"], "pending")
        with patch.object(cal, "sync_record", return_value=("synced", "Synced")) as sync:
            final = rm.retry(first["id"])
            self.assertEqual(sync.call_args.args[0]["event_id"], first["event_id"])
        self.assertEqual(final["calendar_status"], "synced")
        action._schedule_windows.assert_called_once()

    def test_desktop_failure_preserves_record_and_calendar(self):
        with patch.object(action, "_schedule_windows", return_value=""), \
             patch.object(cal, "sync_record", return_value=("synced", "Synced")):
            row = rm.create("A report", self.target, "both")
        self.assertEqual(row["desktop_status"], "pending")
        self.assertEqual(row["calendar_status"], "synced")
        self.assertEqual(rm.get(row["id"])["id"], row["id"])

    def test_edit_keeps_event_identity_and_replaces_revision(self):
        with patch.object(cal, "sync_record", return_value=("synced", "Synced")):
            before = rm.create("A report", self.target, "both")
            after = rm.change(before["id"], message="Review report", when=self.target + timedelta(hours=1))
        self.assertEqual(after["event_id"], before["event_id"])
        self.assertEqual(after["task_name"], before["task_name"])
        self.assertEqual(after["revision"], before["revision"] + 1)
        self.assertFalse(rm.voice_allowed(before["id"], before["revision"]))
        self.assertTrue(rm.voice_allowed(after["id"], after["revision"]))

    def test_cancel_guard_blocks_even_if_scheduler_cleanup_fails(self):
        row = rm.create("Report", self.target, "desktop")
        script = (self.root / (row["task_name"] + ".py")).read_text(encoding="utf-8")
        with patch.object(rm, "_cancel_desktop", side_effect=RuntimeError("Cleanup pending")):
            result = rm.finish(row["id"])
        self.assertEqual(result["state"], "cancelled")
        self.assertFalse(rm.voice_allowed(row["id"], row["revision"]))
        with self.assertRaises(SystemExit):
            exec(compile(script, "reminder.py", "exec"), {})

    def test_old_script_cannot_fire_after_edit(self):
        row = rm.create("Report", self.target, "desktop")
        script = (self.root / (row["task_name"] + ".py")).read_text(encoding="utf-8")
        rm.change(row["id"], when=self.target + timedelta(days=1))
        with self.assertRaises(SystemExit):
            exec(compile(script, "reminder.py", "exec"), {})

    def test_guard_fires_once_and_preserves_focus_silence(self):
        row = rm.create("Report's <draft>\nSecond line", self.target, "desktop")
        row["timestamp"] = 1
        rm._save(row)
        (self.root / "config").mkdir()
        (self.root / "config" / "api_keys.json").write_text('{"focus_mode": true}')
        script = (self.root / (row["task_name"] + ".py")).read_text(encoding="utf-8")
        popup = Mock()
        ctypes = SimpleNamespace(windll=SimpleNamespace(user32=SimpleNamespace(MessageBoxW=popup)))
        with patch.dict("sys.modules", {"ctypes": ctypes}):
            exec(compile(script, "reminder.py", "exec"), {})
            with self.assertRaises(SystemExit):
                exec(compile(script, "reminder.py", "exec"), {})
        popup.assert_called_once()
        self.assertEqual(popup.call_args.args[1], row["message"])
        self.assertFalse(popup.call_args.args[3] & 0x40)
        self.assertTrue(rm.get(row["id"])["fired_at"])
        rm._save(row)  # A slow Calendar response must not overwrite the fired flag.
        self.assertTrue(rm.get(row["id"])["fired_at"])

    def test_due_is_not_automatically_completed(self):
        row = rm.create("Report", self.target, "desktop")
        row["timestamp"] = 1
        rm._save(row)
        self.assertEqual(rm.list_reminders()[0]["display_state"], "due")
        self.assertEqual(rm.get(row["id"])["state"], "upcoming")
        with patch.object(rm, "_cancel_desktop"):
            rm.finish(row["id"], "completed")
        self.assertEqual(rm.list_reminders()[0]["display_state"], "completed")

    def test_snooze_keeps_same_record_and_rejects_terminal_reminders(self):
        row = rm.create("Report", self.target, "desktop")
        after = rm.snooze(row["id"], 10)
        self.assertEqual(after["id"], row["id"])
        self.assertLess(abs(after["timestamp"] - (datetime.now().timestamp() + 600)), 5)
        with patch.object(rm, "_cancel_desktop"):
            rm.finish(row["id"])
        with self.assertRaises(ValueError):
            rm.snooze(row["id"])

    def test_calendar_only_never_schedules_desktop(self):
        with patch.object(cal, "sync_record", return_value=("synced", "Synced")):
            row = rm.create("Report", self.target, "calendar")
        self.assertEqual(row["desktop_status"], "off")
        action._schedule_windows.assert_not_called()

    def test_invalid_time_or_empty_message_creates_nothing(self):
        for message, when in (("", self.target), ("Report", "not a date"), ("Report", "2000-01-01T12:00")):
            with self.assertRaises(ValueError):
                rm.create(message, when, "desktop")
        self.assertEqual(rm.list_reminders(), [])

    def test_action_create_list_cancel_uses_same_id(self):
        result = action.reminder(dict(message="Report", delay_minutes=2, destination="desktop"))
        self.assertIn("Desktop alert scheduled", result)
        row = rm.list_reminders()[0]
        self.assertIn(row["id"], action.reminder({"operation": "list"}))
        with patch.object(rm, "_cancel_desktop"):
            result = action.reminder(dict(operation="cancel", reminder_id=row["id"]))
        self.assertIn("cancelled", result)


class CalendarSync(unittest.TestCase):
    def setUp(self):
        p = patch.object(cal, "_headers", return_value={"Authorization": "Bearer test"})
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(cal, "_connection_identity", return_value="test-connection")
        p.start()
        self.addCleanup(p.stop)
        self.row = dict(id="abc", event_id="crocksabc", message="Report", state="upcoming",
                        when="2030-01-01T18:00:00+05:30", calendar_status="pending")
        self.event = {"id": "crocksabc", "etag": "version1", "extendedProperties": {"private": {"crocksReminder": "abc"}}}

    def test_create_uses_stable_id_and_local_offset(self):
        with patch.object(cal.requests, "get", return_value=response(404)), \
             patch.object(cal.requests, "post", return_value=response(body=self.event)) as post:
            self.assertEqual(cal.sync_record(self.row)[0], "synced")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["id"], "crocksabc")
        self.assertTrue(body["start"]["dateTime"].endswith("+05:30"))
        self.assertEqual(body["reminders"]["overrides"], [{"method": "popup", "minutes": 0}])

    def test_uncertain_create_retry_updates_same_event(self):
        with patch.object(cal.requests, "get", return_value=response(body=self.event)), \
             patch.object(cal.requests, "post") as post, \
             patch.object(cal.requests, "patch", return_value=response(body=self.event)) as update:
            self.assertEqual(cal.sync_record(self.row)[0], "synced")
        post.assert_not_called()
        self.assertEqual(update.call_args.kwargs["headers"]["If-Match"], "version1")

    def test_id_collision_does_not_modify_unowned_event(self):
        with patch.object(cal.requests, "get", side_effect=[response(404), response(body={"id": "crocksabc"})]), \
             patch.object(cal.requests, "post", return_value=response(409)), \
             patch.object(cal.requests, "patch") as update:
            self.assertEqual(cal.sync_record(self.row)[0], "pending")
        update.assert_not_called()

    def test_cancel_deletes_owned_event_only(self):
        self.row["state"] = "cancelled"
        with patch.object(cal.requests, "get", return_value=response(body=self.event)), \
             patch.object(cal.requests, "delete", return_value=response(204)) as delete:
            self.assertEqual(cal.sync_record(self.row)[0], "removed")
        delete.assert_called_once()

    def test_timeout_is_pending_not_success(self):
        with patch.object(cal.requests, "get", side_effect=TimeoutError):
            self.assertEqual(cal.sync_record(self.row)[0], "pending")

    def test_changed_account_cannot_duplicate_or_falsely_confirm_cancellation(self):
        self.row["calendar_connection"] = "old-connection"
        for state in ("upcoming", "cancelled"):
            self.row["state"] = state
            with patch.object(cal.requests, "get", return_value=response(404)), \
                 patch.object(cal.requests, "post") as post, patch.object(cal.requests, "delete") as delete:
                self.assertEqual(cal.sync_record(self.row)[0], "pending")
            post.assert_not_called()
            delete.assert_not_called()

    def test_missing_previously_synced_event_is_not_recreated(self):
        self.row["calendar_ever_synced"] = True
        with patch.object(cal.requests, "get", return_value=response(404)), \
             patch.object(cal.requests, "post") as post:
            self.assertEqual(cal.sync_record(self.row)[0], "pending")
        post.assert_not_called()


class ReminderUI(unittest.TestCase):
    setUp = ReminderLifecycle.setUp

    def test_reminder_categories_use_lifecycle_state(self):
        from gui.reminders import reminder_matches_category
        pending = {"state": "upcoming", "display_state": "upcoming"}
        due = {"state": "upcoming", "display_state": "due"}
        completed = {"state": "completed", "display_state": "completed"}
        cancelled = {"state": "cancelled", "display_state": "cancelled"}
        for category, row in (("Pending", pending), ("Due", due),
                              ("Completed", completed), ("Cancelled", cancelled)):
            self.assertTrue(reminder_matches_category(row, category))
        self.assertTrue(all(reminder_matches_category(row, "All")
                            for row in (pending, due, completed, cancelled)))
        self.assertFalse(reminder_matches_category(due, "Pending"))
        self.assertFalse(reminder_matches_category(completed, "Due"))

    def test_typed_relative_sentence_preview_and_save(self):
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QTest
        from PyQt6.QtCore import QDateTime
        from gui.reminders import ReminderDialog
        app = QApplication.instance() or QApplication([])
        with patch.object(rm, "_default_destination", return_value="desktop"):
            dialog = ReminderDialog()
        dialog.show()

        def wait():
            for _ in range(150):
                QTest.qWait(10)
                if not dialog._busy:
                    return
            self.fail("Reminder worker did not finish")
        try:
            wait()
            self.assertTrue(dialog.selected_actions.isHidden())
            dialog.when.setDateTime(QDateTime.currentDateTime().addSecs(7200))
            dialog.timing.setCurrentIndex(1)
            dialog.message.setText("Remind me in 2 mins that i had to call my mom")
            self.assertIn("in 2 minutes", dialog.preview.text())
            dialog._submit()
            wait()
            row = rm.list_reminders()[0]
            self.assertEqual(row["message"], "call my mom")
            self.assertAlmostEqual(row["timestamp"] - row["created_at"], 120, delta=2)
            self.assertEqual(dialog.message.text(), "")
            self.assertEqual(dialog.primary.text(), "Add reminder")
            dialog.list.setCurrentRow(0)
            self.assertEqual(dialog.primary.text(), "Save changes")
            self.assertFalse(dialog.selected_actions.isHidden())
        finally:
            dialog.timer.stop()
            dialog.close()

    def test_old_relative_title_does_not_silently_reschedule_when_selected(self):
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QTest
        from gui.reminders import ReminderDialog
        row = rm.create("Call mom", self.target, "desktop")
        row["message"] = "Remind me in 2 mins that i had to call my mom"
        rm._save(row)
        app = QApplication.instance() or QApplication([])
        with patch.object(rm, "_default_destination", return_value="desktop"):
            dialog = ReminderDialog()
        dialog.show()
        try:
            for _ in range(150):
                QTest.qWait(10)
                if not dialog._busy:
                    break
            dialog.list.setCurrentRow(0)
            self.assertEqual(dialog.message.text(), "call my mom")
            when, delay, _ = dialog._timing_values()
            self.assertIsNone(delay)
            self.assertAlmostEqual(when.timestamp(), row["timestamp"], delta=1)
            self.assertEqual(rm.get(row["id"])["message"], row["message"])
        finally:
            dialog.timer.stop()
            dialog.close()

    def test_google_connect_available_without_enabling_auto_copy(self):
        from PyQt6.QtWidgets import QApplication, QPushButton
        from gui.overlays import PluginSettingsOverlay
        app = QApplication.instance() or QApplication([])
        panel = PluginSettingsOverlay([dict(cal.SETTINGS, values={"enabled": False, "advanced": False})])
        panel.show()
        app.processEvents()
        try:
            connect = next(b for b in panel.findChildren(QPushButton) if b.text() == "Connect Google")
            self.assertFalse(connect.isHidden())
            client = panel._widgets[("calendar_reminders", "client_file")]
            self.assertTrue(client.isHidden())
            panel._widgets[("calendar_reminders", "advanced")].setChecked(True)
            self.assertFalse(client.isHidden())
        finally:
            panel.close()

    def test_manager_create_edit_and_cancel(self):
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QTest
        from gui.reminders import ReminderDialog
        app = QApplication.instance() or QApplication([])
        with patch.object(rm, "_default_destination", return_value="desktop"):
            dialog = ReminderDialog()
        dialog.show()

        def wait():
            for _ in range(150):
                QTest.qWait(10)
                if not dialog._busy:
                    return
            self.fail("Reminder worker did not finish")
        try:
            wait()
            dialog.message.setText("UI reminder")
            dialog._create()
            wait()
            self.assertEqual(dialog.list.count(), 1)
            dialog.list.setCurrentRow(0)
            dialog.message.setText("Updated reminder")
            dialog._edit()
            wait()
            self.assertEqual(rm.list_reminders()[0]["message"], "Updated reminder")
            with patch.object(rm, "_cancel_desktop"):
                dialog._change("cancel")
                wait()
            dialog.filter.setCurrentText("Cancelled")
            self.assertEqual(dialog.list.count(), 1)
        finally:
            dialog.timer.stop()
            dialog.close()


if __name__ == "__main__":
    unittest.main()
