"""Read-only diagnostics for an existing browser; never type or send."""
import sys
import re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plugins import whatsapp_tools as wa

if "--cold-worker" in sys.argv or "--rotating-workers" in sys.argv:
    from concurrent.futures import ThreadPoolExecutor
    from memory.config_manager import get_plugin_config
    config = get_plugin_config("whatsapp_tools")
    for index in range(3 if "--rotating-workers" in sys.argv else 1):
        with ThreadPoolExecutor(max_workers=1) as pool:
            ok, detail = pool.submit(wa._test_status, config).result(timeout=45)
        print("Fresh worker", index + 1, "saved mode:", config.get("mode", "auto"), "connected:", ok, "detail:", detail)
    raise SystemExit(0)

if "--desktop" in sys.argv:
    from pywinauto import Desktop
    win, reason = wa._desktop_send_window(Desktop(backend="uia"))
    print("Desktop available:", win is not None, reason)

active = wa._open_chat_list()
print("Verified WhatsApp browser:", bool(active))
print("Native WhatsApp windows:", len(wa._find_whatsapp_handles()[0]))
if "--unread-worker" in sys.argv:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        ok, items, detail = pool.submit(wa._scan_unread_auto).result(timeout=45)
    print("Saved-mode unread worker:", ok, "entries:", len(items), "detail:", detail)
if active:
    host, doc, _ = active
    print("Origin recheck:", wa._verified_browser_document(host, doc))
    for editor in doc.descendants(control_type="Edit"):
        bottom = editor.rectangle().top > doc.rectangle().bottom - 160
        try:
            print("Editor:", "composer" if bottom else "search",
                  "read_only:", editor.iface_value.CurrentIsReadOnly,
                  "text_pattern:", bool(editor.iface_text),
                  "empty:", not bool(editor.iface_value.CurrentValue.strip()))
        except Exception as exc:
            print("Editor unavailable:", type(exc).__name__)

if "--verify-contact" in sys.argv and active:
    contact = sys.argv[sys.argv.index("--verify-contact") + 1]
    ok, rows, reason = wa._desktop_messages(active[1], contact, 10, current_only=True,
                                           browser_host=active[0], records=True)
    print("Existing browser chat verified:", ok, "record count:", len(rows))
    print("Existing outgoing hi receipts:", [r["status"] for r in rows
          if r["direction"] == "outgoing" and r["body"] == "hi"])

if "--select-contact" in sys.argv:
    contact = sys.argv[sys.argv.index("--select-contact") + 1]
    ok, rows, reason = wa._read_desktop_chat(contact, limit=1)
    print("Desktop contact selected and read:", ok, "row count:", len(rows),
          "reason:", "verified" if ok else reason)

if "--structure" in sys.argv:
    from pywinauto import Desktop
    from pywinauto.uia_defines import IUIA
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.uia_element_info import UIAElementInfo
    sources = [("browser", active[1])] if active else []
    for handle, *_ in wa._find_whatsapp_handles()[0]:
        host = Desktop(backend="uia").window(handle=handle).wrapper_object()
        sources.append(("desktop", host))
    for source, root in sources:
        element = root.element_info.element
        if root.element_info.control_type != "Document":
            element = element.FindFirst(4, IUIA().iuia.CreatePropertyCondition(30003, 50030))
        if not element:
            continue
        doc = UIAWrapper(UIAElementInfo(element))
        print(source, "bounds", root.rectangle())
        for edit in doc.descendants(control_type="Edit"):
            print(source, "edit label", edit.window_text(), "bounds", edit.rectangle())
        for kind in ("ListItem", "DataItem"):
            rows = doc.descendants(control_type=kind)
            print(source, kind, "count", len(rows))
            for row in rows[-6:]:
                try:
                    raw = doc.iface_text.RangeFromChild(row.element_info.element).GetText(-1)
                    parts = [repr(s) if re.fullmatch(r"(?:You:|hi|Sent|Delivered|Read|\d{1,2}:\d{2}(?: [AP]M)?|[^\w]+)", s, re.I) or s.startswith("Press ")
                             else f"<text {len(s)} chars; you_prefix={s.startswith('You:')}>"
                             for s in raw.splitlines()]
                    print(source, kind, "text structure", parts, "bounds", row.rectangle())
                    print("status controls", [c.window_text() for c in row.descendants()
                          if c.window_text().lower() in ("sent", "delivered", "read", "pending")])
                    if row is rows[-1]:
                        print("last row children", [(c.element_info.control_type,
                            c.window_text() if c.window_text().lower() in ("hi", "sent", "delivered", "read", "pending")
                            or c.window_text().startswith("Press ") else "<masked>",
                            c.element_info.automation_id) for c in row.descendants()])
                        if raw.splitlines()[:2] == ["You:", "hi"]:
                            print("Known hi row metadata:", repr(raw),
                                  [(c.element_info.control_type, c.window_text()) for c in row.descendants()])
                except Exception as exc:
                    print(type(exc).__name__)
