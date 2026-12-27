"""Offline CROCKS demo regression checks. No real messages or Notion writes."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import unittest
from unittest.mock import patch, Mock
from plugins import _whatsapp_core as route, whatsapp_tools as wa, notion
from memory import daily_log
from pathlib import Path

class Demo(unittest.TestCase):
    def setUp(self):
        route._attempts.clear()
        for name, result in (("_use_open_web", None), ("_find_whatsapp_handles", ([], []))):
            p = patch.object(wa, name, return_value=result)
            p.start()
            self.addCleanup(p.stop)

    def test_routes(self):
        with patch.object(route.platform, "system", return_value="Windows"), \
             patch.object(wa, "_find_whatsapp_handles", return_value=([], [])), \
             patch.object(wa, "_auto_web_available", return_value=True), \
             patch.object(wa, "_send_web", side_effect=wa._WebUnavailable), \
             patch.object(wa, "_send_desktop", return_value=(True, "ok")) as desktop:
            self.assertTrue(route.dispatch("Demo", "Hi")[0])
            self.assertFalse(route.dispatch("demo", "hi", "desktop")[0])
            desktop.assert_called_once()
            with patch.object(wa,"_send_web",return_value=(False,"unconfirmed")):
                self.assertFalse(route.dispatch("Demo","different")[0])
                self.assertFalse(route.dispatch("Demo","different","desktop")[0])
                desktop.assert_called_once()

    def test_auto_prefers_open_desktop_over_separate_web_profile(self):
        with patch.object(route.platform, "system", return_value="Windows"), \
             patch.object(wa, "_find_whatsapp_handles", return_value=([(123, "", "", True)], [])), \
             patch.object(wa, "_auto_web_available", return_value=True), \
             patch.object(wa, "_send_web", return_value=(True, "confirmed")) as web, \
             patch.object(wa, "_send_desktop", return_value=(True, "confirmed")) as desktop:
            self.assertTrue(route.dispatch("Demo", "hello")[0])
            web.assert_not_called()
            desktop.assert_called_once_with("Demo", "hello")

    def test_explicit_desktop_still_uses_desktop(self):
        with patch.object(wa, "_send_web") as web, \
             patch.object(wa, "_send_desktop", return_value=(True, "confirmed")) as desktop:
            self.assertTrue(route.dispatch("Demo", "hello", "desktop")[0])
            desktop.assert_called_once_with("Demo", "hello")
            web.assert_not_called()

    def test_auto_without_web_uses_desktop(self):
        with patch.object(route.platform, "system", return_value="Windows"), \
             patch.object(wa, "_auto_web_available", return_value=False), \
             patch.object(wa, "_send_web") as web, \
             patch.object(wa, "_send_desktop", return_value=(True, "confirmed")):
            self.assertTrue(route.dispatch("Demo", "hello")[0])
            web.assert_not_called()

    def test_web_boundary(self):
        with patch("playwright.sync_api.sync_playwright"), patch.object(wa,"_open_wa_context") as context, \
             patch.object(wa,"_goto_wa_ready",return_value=False) as ready, \
             patch.object(wa,"_web_chat_identity",return_value="Demo"), \
             patch.object(wa,"_open_web_chat_page",return_value=(True,"Demo")):
            with self.assertRaises(wa._WebUnavailable):
                wa._send_web("Demo","hello",allow_fallback=True)
            ready.return_value=True
            page=context.return_value.pages[0]
            page.locator.return_value.first.inner_text.side_effect=["","hello","hello"]
            page.locator.return_value.first.click.side_effect=TimeoutError()
            page.evaluate.return_value=[]
            ok,detail=wa._send_web("Demo","hello",allow_fallback=True)
            self.assertFalse(ok)
            self.assertIn("unconfirmed",detail)

    def test_action(self):
        from actions.send_message import send_message
        with patch.object(route,'dispatch',return_value=(False,"blocked")) as fn:
            msg=send_message(dict(receiver='Demo',platform='WhatsApp',message_text='test'))
            self.assertIn('status=failed',msg)
            fn.assert_called_once()

    def test_read_closed_desktop(self):
        with patch.object(wa, "_open_tab_data", return_value=(False,[],'')), \
             patch.object(wa,"_find_whatsapp_handles",return_value=([],[])), \
             patch.object(wa,"_auto_web_available",return_value=False), \
             patch.object(wa,"_read_desktop_chat",return_value=(True,["example"],"Demo")) as desktop:
            self.assertTrue(wa._read_chat_auto('Demo',cfg={'mode':'auto'})[0])
            desktop.assert_called_once()

    def test_export(self):
        sample=['[Incoming] Please draft the poster','[Incoming] Nina please review the budget','[Me] Please book a room']
        tasks=[dict(source=1,task='Draft poster'),dict(source=2,task='Review budget',team=True,assignee='Nina'),dict(source=3,task='Book room')]
        with patch("memory.config_manager.get_plugin_enabled",return_value=True), \
             patch.object(wa,"_read_chat_auto",return_value=(True,sample,'Demo')), \
             patch("core.gemini.as_json",return_value={'tasks':tasks}), \
             patch.object(notion,"_cfg",return_value=dict(mode='api',api_token='fake',parent_page_id='a'*32,task_layout='per_chat')), \
             patch.object(notion,"_children",return_value=[]) as children, \
             patch.object(notion,"save_to_notion",return_value=(True,'ok')) as create, \
             patch.object(notion,"_append_page",return_value=(True,'ok')) as append, \
             patch.object(daily_log,"record_assignment",return_value=False):
            result=wa.run(dict(action='analyze_chat',save_to_notion=True,contact='Demo'))
            for label in ['Assigned to the team','Nina','I delegated','Task assigned to me']:
                self.assertIn(label,result)
            self.assertEqual(create.call_args.kwargs['title'],'Demo Tasks')
            note=create.call_args.kwargs['content']
            child={'type':'child_page','id':'child','child_page':{'title':'Demo Tasks'}}
            children.side_effect=[[child],[],[child],[{'type':'paragraph','paragraph':{'rich_text':[{'plain_text':line}]}} for line in note.splitlines() if line]]
            self.assertTrue(notion.save_chat_tasks('Demo',note)[0])
            self.assertIn('Already saved',notion.save_chat_tasks('Demo',note)[1])
            append.assert_called_once()

    def test_mixed_reexport(self):
        old = "From: Demo\nSent: 12:00\nTask: First"
        new = "From: Demo\nSent: 12:30\nTask: Second"
        child = {"id":"id", "type":"child_page","child_page":{"title":"Demo Tasks"}}
        previous = [{"type":"paragraph","paragraph":{"rich_text":[{"plain_text":line}]}}
                    for line in old.splitlines()]
        with patch.object(notion,"_cfg",return_value=dict(mode="api",api_token="fake",parent_page_id="a"*32)), \
             patch.object(notion,"_children",side_effect=[[child],previous]), \
             patch.object(notion,"_append_page",return_value=(True,"ok")) as append:
            self.assertTrue(notion.save_chat_tasks("Demo","Task assigned to me\n"+old+"\n"+new)[0])
            self.assertEqual(append.call_args.args[2],"Task assigned to me\n"+new)

    def test_uncertain_send(self):
        from actions.send_message import send_message
        with patch.object(route,"dispatch",return_value=(False,"Send unconfirmed. Check the chat before retrying.")):
            msg=send_message(dict(receiver="Demo",platform="WhatsApp",message_text="test"))
            self.assertIn("status=unverified",msg)

    def test_today(self):
        with patch.object(daily_log,'_read_day',return_value={'app_usage':{'JARVIS / CROCK':5,'CROCKS':7}}):
            rows=daily_log.get_today_summary('2001-01-01')['app_usage']
            self.assertEqual([(r['app'],r['seconds']) for r in rows],[('CROCKS',12)])

    def test_scroll_and_button(self):
        from PyQt6.QtWidgets import QApplication,QPushButton
        from PyQt6.QtCore import Qt,QPoint,QPointF
        from PyQt6.QtGui import QWheelEvent
        from PyQt6.QtTest import QTest
        from gui.overlays import PluginSettingsOverlay
        app=QApplication.instance() or QApplication([])
        panel=PluginSettingsOverlay([dict(wa.PLUGIN_SETTINGS,values={'mode':'auto','task_contacts':'Demo'})])
        panel.resize(480,580)
        panel.show()
        app.processEvents()
        mode=panel._widgets['whatsapp_tools','mode']
        for _ in range(4):
            event=QWheelEvent(QPointF(4,4),QPointF(4,4),QPoint(),QPoint(0,-120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
            app.sendEvent(mode,event)
        self.assertEqual(mode.currentData(),'auto')
        btn=next(x for x in panel.findChildren(QPushButton) if x.text()=='Save tasks to Notion')
        from PyQt6.QtWidgets import QComboBox
        chat=next(c for c in panel.findChildren(QComboBox) if c.isEditable())
        chat.setCurrentText('Demo')
        with patch('memory.config_manager.save_plugin_config'),patch.object(wa,'export_chat',return_value=(True,'ok')) as export:
            btn.click()
            QTest.qWait(150)
            export.assert_called_once_with({'contact':'Demo'})
            self.assertTrue(btn.isEnabled())
        panel.close()

if __name__=='__main__':
    unittest.main()
