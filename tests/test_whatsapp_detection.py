"""Browser detection during search, UI refresh and stale-window enumeration."""
import unittest
from unittest.mock import Mock, patch
from plugins import whatsapp_tools as wa


class BrowserDetection(unittest.TestCase):
    def setUp(self):
        self.desktop, self.win, self.doc, self.grid = (Mock() for _ in range(4))
        self.win.handle = 42
        self.doc.element_info.runtime_id = [1, 2, 3]
        self.desktop.windows.return_value = [self.win]
        self.win.descendants.return_value = [self.doc]
        self.doc.descendants.return_value = [self.grid]
        self.grid.is_visible.return_value = True
        for p in (patch("pywinauto.Desktop", return_value=self.desktop),
                  patch.object(wa, "_proc_name_for_pid", return_value="chrome.exe"),
                  patch.object(wa, "_verified_browser_document", return_value=True),
                  patch.object(wa.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_hidden_first_grid_does_not_hide_readable_grid(self):
        hidden = Mock()
        hidden.is_visible.return_value = False
        self.doc.descendants.return_value = [hidden, self.grid]
        self.assertEqual(wa._open_chat_list(), (self.win, self.doc, self.grid))

    def test_stale_first_grid_is_skipped(self):
        stale = Mock()
        stale.is_visible.side_effect = RuntimeError("replaced control")
        self.doc.descendants.return_value = [stale, self.grid]
        self.assertEqual(wa._open_chat_list(), (self.win, self.doc, self.grid))

    def test_search_panel_can_identify_login_without_a_chat_grid(self):
        self.doc.descendants.return_value = []
        with patch.object(wa, "_logged_in_web_controls", return_value=True):
            self.assertEqual(wa._open_chat_list(), (self.win, self.doc, None))
            ok, rows, detail = wa._open_tab_data()
        self.assertTrue(ok)
        self.assertEqual(rows, [])
        self.assertIn("chat list", detail)
        self.assertIn("No new QR login", detail)

    def test_login_page_is_not_mistaken_for_connected_session(self):
        self.doc.descendants.return_value = []
        with patch.object(wa, "_logged_in_web_controls", return_value=False):
            self.assertIsNone(wa._open_chat_list())

    def test_closed_window_does_not_abort_other_browser_scan(self):
        stale = Mock()
        stale.descendants.side_effect = RuntimeError("closed window")
        self.desktop.windows.return_value = [stale, self.win]
        self.assertEqual(wa._open_chat_list(), (self.win, self.doc, self.grid))

    def test_duplicate_document_wrappers_do_not_look_like_two_accounts(self):
        self.win.descendants.return_value = [self.doc, self.doc]
        self.assertEqual(wa._open_chat_list(), (self.win, self.doc, self.grid))

    def test_distinct_windows_require_account_disambiguation(self):
        second = Mock()
        second.handle = 99
        second.descendants.return_value = [self.doc]
        self.desktop.windows.return_value = [self.win, second]
        with self.assertRaises(wa._AmbiguousOpenWeb):
            wa._open_chat_list()
        with patch.object(wa, "_desktop_messages") as compose:
            result = wa._use_open_web("Demo", body="hello")
        self.assertFalse(result[0])
        compose.assert_not_called()


    def test_auto_connected_browser_does_not_report_desktop_failure(self):
        with patch.object(wa, "_open_tab_data", return_value=(True, [], "WhatsApp Web connected.")), \
             patch.object(wa, "_scan_unread_auto") as fallback:
            ok, detail = wa._test_status({"mode": "auto"})
        self.assertTrue(ok)
        self.assertIn("logged-in browser", detail)
        self.assertNotIn("Desktop", detail)
        fallback.assert_not_called()

    def test_unread_search_result_label_matches_contact_after_count_prefix(self):
        self.assertTrue(wa._contact_label_matches("1 unread message Shain 12:08 am Hi", "Shain"))
        self.assertTrue(wa._contact_label_matches("Shain — last message", "Shain"))
        self.assertTrue(wa._contact_label_matches("+91 9715518253 12:08 am", "9715518253"))
        self.assertFalse(wa._contact_label_matches("Shalini 12:08 am", "Shain"))

    def test_phone_formatting_matches_full_number_and_country_code(self):
        self.assertTrue(wa._contact_label_matches("+91 97155 18253", "9715518253"))
        self.assertTrue(wa._contact_label_matches("9715518253", "+919715518253"))
        self.assertFalse(wa._contact_label_matches("+91 97155 18253", "9715518254"))


if __name__ == "__main__":
    unittest.main()
