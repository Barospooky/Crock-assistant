"""Read-only WhatsApp Web diagnostics. Never fills a composer or clicks Send."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import Locator, sync_playwright
from plugins import whatsapp_tools as wa


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contact", required=True)
    parser.add_argument("--read", action="store_true", help="Also verify the full chat-analysis read path without a model call")
    args = parser.parse_args()
    original_click = Locator.click

    def click_with_diagnostics(locator, *pos, **kw):
        try:
            return original_click(locator, *pos, **kw)
        except Exception as exc:
            print("Selection detail:", str(exc)[:3500], flush=True)
            raise

    with sync_playwright() as p:
        ctx = wa._open_wa_context(p, headless=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ready = wa._goto_wa_ready(page)
            print("Linked session ready:", ready, flush=True)
            if not ready:
                print("QR required:", wa._web_qr_required, flush=True)
                return
            with patch.object(Locator, "click", click_with_diagnostics):
                ok, detail = wa._open_web_chat_page(page, args.contact)
            print("Requested chat verified:", ok, flush=True)
            if not ok:
                print("Reason:", detail, flush=True)
                shot = Path(__file__).resolve().parents[1] / "screenshots" / "whatsapp-check.png"
                shot.parent.mkdir(exist_ok=True)
                page.screenshot(path=str(shot))
                print("Screenshot saved:", shot, flush=True)
            print("Editable composers:", page.locator(wa._WA_COMPOSER).count(), flush=True)
            print("Loaded message rows:", page.locator('#main .message-in, #main .message-out').count(), flush=True)
        finally:
            ctx.close()
    if args.read:
        import json
        from core import outcome
        result = wa.run({"action": "analyze_chat", "contact": args.contact, "limit": 10})
        try:
            evidence = json.loads(outcome.unwrap(result))
        except (ValueError, TypeError):
            print("Chat read failed:", result, flush=True)
        else:
            print("Analysis evidence ready:", len(evidence.get("messages_oldest_to_newest", [])), "messages", flush=True)


if __name__ == "__main__":
    main()
