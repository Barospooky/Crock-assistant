"""Regression cases for real UIA receipt format and explicit transport choice."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from plugins import whatsapp_tools as wa, _whatsapp_core as routing
from actions.send_message import send_message


class WhatsAppReceipts(unittest.TestCase):
    def test_disappearing_message_receipt(self):
        raw = "You:\nhi\n10:02 pm\n\ufffc\n\ufffc\nThis is a disappearing message\n\ufffc"
        record = wa._uia_message_record(raw, "Shain", ["10:02 pm Delivered "])
        self.assertEqual(record, dict(direction="outgoing", body="hi", time="10:02 pm", status="delivered"))

    def test_incoming_and_unknown_do_not_count_as_outgoing(self):
        incoming = wa._uia_message_record("Shain:\nhi\n10:02 pm", "Shain", ["10:02 pm Delivered"])
        self.assertEqual(incoming["direction"], "incoming")
        self.assertEqual(wa._uia_message_record("hi\n10:02 pm", "Shain")["direction"], "unknown")

    def test_body_is_exact_and_receipt_must_be_metadata(self):
        row = wa._uia_message_record("You:\nhi\nDelivered\n10:02 pm\n\ufffc", "Shain", [])
        self.assertEqual(row["body"], "hi\nDelivered")
        self.assertEqual(row["status"], "")
        row = wa._uia_message_record("You:\nhi\n10:02 pm\n\ufffc", "Shain", ["9:00 pm Delivered"])
        self.assertEqual(row["status"], "")

    def test_submit_once_requires_receipt_and_empty_composer(self):
        field = SimpleNamespace(CurrentIsReadOnly=False, CurrentValue="hi")
        button = Mock()
        button.rectangle.return_value = SimpleNamespace(left=1, top=1, right=2, bottom=2)
        button.iface_invoke.Invoke.side_effect = lambda: setattr(field, "CurrentValue", "")
        pending = dict(direction="outgoing", body="hi", status="")
        delivered = dict(pending, status="delivered")
        recent = Mock(side_effect=[[], [pending], [delivered]])
        with patch.object(wa.time, "sleep"):
            ok, _ = wa._submit_composer(field, "hi", lambda: True, recent, lambda: [button])
        self.assertTrue(ok)
        button.iface_invoke.Invoke.assert_called_once()

    def test_pending_receipt_never_claims_success_or_retries(self):
        field = SimpleNamespace(CurrentIsReadOnly=False, CurrentValue="hi")
        button = Mock()
        button.rectangle.return_value = SimpleNamespace(left=1, top=1, right=2, bottom=2)
        button.iface_invoke.Invoke.side_effect = lambda: setattr(field, "CurrentValue", "")
        pending = dict(direction="outgoing", body="hi", status="")
        recent = Mock(side_effect=[[]] + [[pending]] * 10)
        with patch.object(wa.time, "sleep"):
            ok, detail = wa._submit_composer(field, "hi", lambda: True, recent, lambda: [button])
        self.assertFalse(ok)
        self.assertIn("not confirmed", detail)
        button.iface_invoke.Invoke.assert_called_once()

    def test_existing_matching_message_blocks_before_send(self):
        button = Mock()
        with patch.object(wa.time, "sleep"):
            ok, _ = wa._submit_composer(SimpleNamespace(CurrentIsReadOnly=False), "hi", lambda: True,
                lambda: [dict(direction="outgoing", body="hi", status="delivered")], lambda: [button])
        self.assertFalse(ok)
        button.iface_invoke.Invoke.assert_not_called()

    def test_explicit_platform_overrides_saved_auto_mode(self):
        for platform, mode in (("WhatsApp_Desktop", "desktop"), ("WhatsApp Web", "web")):
            with self.subTest(platform=platform), patch.object(routing, "dispatch", return_value=(True, "verified")) as dispatch:
                result = send_message(dict(platform=platform, receiver="Shalini", message_text="hi"))
                dispatch.assert_called_once_with("Shalini", "hi", mode)
                self.assertIn("status=done", result)

    def test_unconfirmed_send_wording_is_not_only_delivery_uncertainty(self):
        with patch.object(routing, "dispatch", return_value=(False, "Send attempted once. Check WhatsApp before retrying.")):
            result = send_message(dict(platform="WhatsApp_Desktop", receiver="Shalini", message_text="hi"))
        self.assertIn("status=unverified", result)
        self.assertIn('Do not say "I have sent it"', result)


if __name__ == "__main__":
    unittest.main()
