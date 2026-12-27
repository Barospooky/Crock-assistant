"""UI regressions: no account access, real credential edits, or remote writes."""
import os
import threading
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from gui.overlays import PluginSettingsOverlay
from plugins import whatsapp_tools, notion
from core.calendar_reminders import SETTINGS


class IntegrationSettingsUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        sections = [dict(whatsapp_tools.PLUGIN_SETTINGS, values={"mode": "web", "cloud_token": "demo-token",
                        "phone_number_id": "123", "poll_seconds": "45", "task_contacts": "Demo"}),
                    dict(notion.PLUGIN_SETTINGS, values={"mode": "api", "api_token": "ntn_demo_only",
                         "parent_page_id": "a" * 32, "saved_page_name": "Demo notes"}),
                    dict(SETTINGS, values={"enabled": False, "client_file": "demo-client.json"})]
        self.panel = PluginSettingsOverlay(sections)
        self.panel.resize(560, 560)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        for timer in self.panel.findChildren(QTimer):
            timer.stop()
        self.panel.close()
        self.panel.deleteLater()
        QTest.qWait(10)

    def test_separate_tabs_keep_optional_whatsapp_controls_collapsed(self):
        self.assertEqual([self.panel.tabs.tabText(i) for i in range(3)], ["WhatsApp", "Notion", "Google Calendar"])
        self.assertFalse(self.panel._disclosures[("whatsapp_tools", "tasks")].isChecked())
        self.assertFalse(self.panel._widgets[("whatsapp_tools", "monitor_tasks")].isVisible())
        self.assertFalse(self.panel._action_buttons["whatsapp_tools"][0].isVisible())
        self.assertTrue(self.panel._action_buttons["whatsapp_tools"][1].isVisible())
        self.panel._disclosures[("whatsapp_tools", "tasks")].setChecked(True)
        self.assertTrue(self.panel._widgets[("whatsapp_tools", "monitor_tasks")].isVisible())

    def test_friendly_mode_labels_preserve_transport_values(self):
        choice = self.panel._widgets[("whatsapp_tools", "mode")]
        self.assertIn("Browser", choice.currentText())
        self.assertEqual(self.panel._gather("whatsapp_tools")["mode"], "web")
        choice.setCurrentIndex(choice.findData("desktop"))
        self.assertEqual(choice.currentText(), "Desktop app")
        self.assertEqual(self.panel._gather("whatsapp_tools")["mode"], "desktop")

    def test_saving_one_tab_never_writes_another_integration(self):
        self.panel.tabs.setCurrentIndex(2)
        self.panel._widgets[("calendar_reminders", "enabled")].setChecked(True)
        with patch("memory.config_manager.save_plugin_config") as save:
            self.panel._save_current()
        save.assert_called_once()
        self.assertEqual(save.call_args.args[0], "calendar_reminders")
        self.assertTrue(save.call_args.args[1]["enabled"])
        self.assertEqual(save.call_args.args[1]["client_file"], "demo-client.json")
        self.assertIn("Google Calendar", self.panel._save_feedback.text())
        self.assertEqual(self.panel._status_labels["calendar_reminders"].text(), "Connection not checked yet.")

    def test_hidden_credentials_and_advanced_interval_are_preserved(self):
        data = self.panel._gather("whatsapp_tools")
        self.assertEqual(data["cloud_token"], "demo-token")
        self.assertEqual(data["phone_number_id"], "123")
        self.assertEqual(data["poll_seconds"], "45")
        self.assertEqual(data["task_contacts"], "Demo")
        notion_data = self.panel._gather("notion")
        self.assertEqual(notion_data["api_token"], "ntn_demo_only")
        self.assertEqual(notion_data["parent_page_id"], "a" * 32)

    def test_tab_switch_does_not_save_or_run_connection_checks(self):
        with patch("memory.config_manager.save_plugin_config") as save, patch.object(self.panel, "_run_action") as run:
            self.panel.tabs.setCurrentIndex(1)
            self.panel.tabs.setCurrentIndex(2)
            self.panel.tabs.setCurrentIndex(0)
        save.assert_not_called()
        run.assert_not_called()

    def test_connection_change_marks_unsaved_and_invalidates_old_status(self):
        self.panel._on_test_done("whatsapp_tools", True, "Connected to browser.")
        choice = self.panel._widgets[("whatsapp_tools", "mode")]
        choice.setCurrentIndex(choice.findData("desktop"))
        self.assertIn("changed", self.panel._status_labels["whatsapp_tools"].text())
        self.assertEqual(self.panel._save_feedback.text(), "Unsaved changes")
        self.panel.tabs.setCurrentIndex(2)
        self.assertEqual(self.panel._save_feedback.text(), "")
        self.panel.tabs.setCurrentIndex(0)
        self.assertEqual(self.panel._save_feedback.text(), "Unsaved changes")

    def test_late_connection_result_cannot_validate_changed_settings(self):
        self.panel._tested_values["whatsapp_tools"] = self.panel._gather("whatsapp_tools")
        choice = self.panel._widgets[("whatsapp_tools", "mode")]
        choice.setCurrentIndex(choice.findData("desktop"))
        self.panel._on_test_done("whatsapp_tools", True, "Connected to old browser settings.")
        self.assertIn("Settings changed during the check", self.panel._status_labels["whatsapp_tools"].text())

    def test_connection_action_cannot_run_twice_concurrently(self):
        started, finish = threading.Event(), threading.Event()
        def check(values):
            started.set()
            finish.wait(2)
            return True, "Connected to test browser."
        run = Mock(side_effect=check)
        with patch("memory.config_manager.save_plugin_config"):
            try:
                self.panel._run_action("whatsapp_tools", run)
                self.assertTrue(started.wait(1))
                self.panel._run_action("whatsapp_tools", run)
                run.assert_called_once()
                self.assertTrue(all(not b.isEnabled() for b in self.panel._action_buttons["whatsapp_tools"]))
            finally:
                finish.set()
                for _ in range(100):
                    QTest.qWait(10)
                    if not self.panel._pending_actions:
                        break
        self.assertFalse(self.panel._pending_actions)
        self.assertTrue(all(b.isEnabled() for b in self.panel._action_buttons["whatsapp_tools"]))
        self.assertIn("Connected", self.panel._status_labels["whatsapp_tools"].text())

    def test_generic_plugin_still_renders_its_own_schema(self):
        panel = PluginSettingsOverlay([dict(namespace="example", title="Example plugin", fields=[
            dict(key="quality", type="choice", options=["fast", "fine"], default="fast"),
            dict(key="secret", type="password", advanced=True)], values={"quality": "fine", "secret": "demo"})])
        try:
            self.assertEqual(panel._gather("example"), {"quality": "fine", "secret": "demo"})
        finally:
            panel.close()
            panel.deleteLater()


if __name__ == "__main__":
    unittest.main()
