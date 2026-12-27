"""Offline tests for per-person Notion task tables, group senders, and linked reminders."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock

from plugins import notion, whatsapp_tools as wa
from memory import daily_log


class PersonTaskTablesTests(unittest.TestCase):
    def test_extract_sender_from_group_prefix(self):
        self.assertEqual(
            wa._extract_sender_from_source(
                "[Incoming] [10:15, 22/12/2026] Shain: Please finish the deck", "Project Group"
            ),
            "Shain",
        )
        self.assertEqual(
            wa._extract_sender_from_source(
                "[Incoming] Please finish the deck", "Shain"
            ),
            "Shain",
        )
        self.assertEqual(
            wa._extract_sender_from_source(
                "[Me] [10:16, 22/12/2026] Me: Raguvaran please check slides", "Project Group"
            ),
            "Me",
        )

    def test_task_note_extracts_group_person_direction_and_normalized_deadline(self):
        future = (datetime.now() + timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
        future_iso = future.strftime("%Y-%m-%d %H:%M")
        msgs = [
            "[Incoming] [10:15, 22/12/2026] Shain: Please send the budget report by tomorrow 5pm",
            "[Me] [10:16, 22/12/2026] Barani: Raguvaran please review the UI mockups by tomorrow 5pm",
        ]
        ai_tasks = [
            {"source": 1, "task": "Send the budget report", "due": "tomorrow 5pm", "due_iso": future_iso, "uncertain": False, "team": False, "assignee": ""},
            {"source": 2, "task": "Review the UI mockups", "due": "tomorrow 5pm", "due_iso": future_iso, "uncertain": False, "team": False, "assignee": "Raguvaran"},
        ]
        records = []
        with patch("core.gemini.as_json", return_value={"tasks": ai_tasks}):
            body = wa._task_note("Project Team", msgs, "tasks", records)
        self.assertIn("Task assigned to me", body)
        self.assertIn("I delegated", body)
        self.assertEqual(len(records), 2)

        _, item1, _ = records[0]
        self.assertEqual(item1["direction"], "assigned_to_me")
        self.assertEqual(item1["person"], "Shain")
        self.assertEqual(item1["sender"], "Shain")
        self.assertEqual(item1["due"], "tomorrow 5pm")
        self.assertEqual(item1["due_iso"], future_iso)

        _, item2, _ = records[1]
        self.assertEqual(item2["direction"], "assigned_by_me")
        self.assertEqual(item2["person"], "Raguvaran")
        self.assertEqual(item2["due_iso"], future_iso)

    def test_save_structured_tasks_creates_sections_per_person_tables_and_dedupes(self):
        pages_created = []
        dbs_created = []
        rows_inserted = []
        seen_ids = set()

        def fake_children(token, pid):
            return []

        def fake_post(url, headers=None, json=None, timeout=None):
            resp = MagicMock()
            if url.endswith("/databases"):
                dbs_created.append(json)
                resp.status_code = 201
                resp.json.return_value = {"id": f"db-{len(dbs_created)}"}
                return resp
            if url.endswith("/query"):
                tid = json["filter"]["rich_text"]["equals"]
                resp.status_code = 200
                resp.json.return_value = {"results": [{"id": "existing"}] if tid in seen_ids else []}
                return resp
            if url.endswith("/pages"):
                parent = json["parent"]
                if "page_id" in parent:
                    title = json["properties"]["title"]["title"][0]["text"]["content"]
                    pages_created.append((parent["page_id"], title))
                    resp.status_code = 201
                    resp.json.return_value = {"id": f"page-{title.replace(' ', '_')}"}
                    return resp
                rows_inserted.append(json)
                tid = json["properties"]["Task ID"]["rich_text"][0]["text"]["content"]
                seen_ids.add(tid)
                resp.status_code = 201
                resp.json.return_value = {"id": f"row-{len(rows_inserted)}"}
                return resp
            raise AssertionError(f"Unexpected POST {url}")

        records = [
            ("k1", {"direction": "assigned_to_me", "person": "Shain", "contact": "Work Group", "task": "Send report", "due": "tomorrow 5pm", "due_iso": "2026-12-23 17:00", "sent": "10:15"}, "src1"),
            ("k2", {"direction": "assigned_by_me", "person": "Raguvaran", "contact": "Work Group", "task": "Raguvaran - Check UI", "due": "", "due_iso": "", "sent": "10:16"}, "src2"),
        ]
        cfg = {"mode": "api", "api_token": "ntn_fake", "parent_page_id": "a" * 32, "task_layout": "per_person_tables"}
        with patch.object(notion, "_cfg", return_value=cfg), \
             patch.object(notion, "_children", side_effect=fake_children), \
             patch.object(notion.requests, "post", side_effect=fake_post):
            ok, msg, row_ids = notion.save_structured_tasks("Work Group", "body", records)
            self.assertTrue(ok, msg)
            self.assertEqual(set(row_ids.keys()), {"k1", "k2"})
            expected_parent = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
            self.assertIn((expected_parent, "Assigned to Me"), pages_created)
            self.assertIn((expected_parent, "I Assigned"), pages_created)
            self.assertIn(("page-Assigned_to_Me", "Shain"), pages_created)
            self.assertIn(("page-I_Assigned", "Raguvaran"), pages_created)
            self.assertEqual([d["title"][0]["text"]["content"] for d in dbs_created], ["Shain Tasks", "Raguvaran Tasks"])
            self.assertTrue(all(d["is_inline"] for d in dbs_created))

            # Re-saving same tasks skips duplicates
            ok2, msg2, row_ids2 = notion.save_structured_tasks("Work Group", "body", records)
            self.assertTrue(ok2)
            self.assertIn("Already saved", msg2)
            self.assertEqual(row_ids2, {})
            self.assertEqual(len(rows_inserted), 2)

    def test_export_tasks_schedules_both_directions_with_linked_calendar_and_patches_label(self):
        future = (datetime.now() + timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
        future_iso = future.strftime("%Y-%m-%d %H:%M")
        records = [
            ("k1", {"group": "Task assigned to me", "direction": "assigned_to_me", "contact": "Work Group", "person": "Shain", "sender": "Shain", "task": "Send report", "due": "tomorrow 5pm", "due_iso": future_iso, "sent": "10:15"}, "[Incoming] [10:15, 22/12/2026] Shain: Send report by tomorrow 5pm"),
            ("k2", {"group": "I delegated", "direction": "assigned_by_me", "contact": "Work Group", "person": "Raguvaran", "sender": "Me", "task": "Raguvaran - Check slides", "due": "tomorrow 5pm", "due_iso": future_iso, "sent": "10:16"}, "[Me] [10:16, 22/12/2026] Me: Raguvaran check slides by tomorrow 5pm"),
            ("k3", {"group": "Task assigned to me", "direction": "assigned_to_me", "contact": "Work Group", "person": "Shain", "sender": "Shain", "task": "Fabricated due", "due": "next Monday", "due_iso": future_iso, "sent": "10:17"}, "[Incoming] [10:17, 22/12/2026] Shain: Fabricated due"),
        ]
        cal_cfg = {"enabled": True, "task_alerts": True}
        notion_cfg = {"mode": "api", "api_token": "ntn_fake", "parent_page_id": "a" * 32, "task_layout": "per_person_tables"}
        with patch.object(notion, "_cfg", return_value=notion_cfg), \
             patch("memory.config_manager.get_plugin_config", return_value=cal_cfg), \
             patch.object(notion, "save_structured_tasks", return_value=(True, "Saved.", {"k1": "r1", "k2": "r2", "k3": "r3"})), \
             patch.object(notion, "update_task_reminder_label") as patch_label, \
             patch.object(daily_log, "record_assignment", return_value=True), \
             patch("core.reminders.create", return_value={"calendar_status": "synced"}) as create_rem:
            ok, msg = wa._export_tasks("Work Group", "body", records)
            self.assertTrue(ok)
            self.assertEqual(create_rem.call_count, 2)
            # First call: assigned to me
            self.assertTrue(create_rem.call_args_list[0].args[0].startswith("WhatsApp task:"))
            self.assertEqual(create_rem.call_args_list[0].kwargs["destination"], "both")
            # Second call: delegated follow-up
            self.assertTrue(create_rem.call_args_list[1].args[0].startswith("Follow up:"))
            self.assertEqual(create_rem.call_args_list[1].kwargs["destination"], "both")
            # Third record rejected because "next Monday" is not in source
            patch_label.assert_any_call("r1", "Calendar + Assistant")
            patch_label.assert_any_call("r2", "Calendar + Assistant")
            patch_label.assert_any_call("r3", "Needs confirmation")


if __name__ == "__main__":
    unittest.main()
