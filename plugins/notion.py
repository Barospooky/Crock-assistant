"""plugins/notion.py — Drop-in Notion plugin (API mode + Browser/Chrome mode + Notion->WhatsApp).

Configure in SETUP -> PLUGIN SETTINGS -> NOTION.
- API mode: free Notion Integration Token (ntn_... / secret_...) — fastest, works in background.
- Browser mode (no token needed): drives notion.so via a persistent Chromium/Chrome profile
  (~/.jarvis_profiles/notion) so you log in once and JARVIS can read/create pages directly.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Optional

import requests

from memory.config_manager import get_plugin_config

_NOTION_API = "https://api.notion.com/v1"
_NOTION_VERSION = "2022-06-28"
_TIMEOUT = 15
_PROFILE_DIR = Path.home() / ".jarvis_profiles" / "notion"
_browser_lock = threading.Lock()


def _extract_notion_id(raw: str) -> str:
    """Accept a raw 32-char UUID, hyphenated UUID, or full Notion page/db URL."""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.search(r"([0-9a-fA-F]{32})", s.replace("-", ""))
    if not m:
        return s
    h = m.group(1).lower()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Notion-Version": _NOTION_VERSION,
        "Content-Type": "application/json",
    }


def _cfg() -> dict:
    return get_plugin_config("notion")


def _effective_mode(cfg: dict | None = None) -> str:
    cfg = cfg if cfg is not None else _cfg()
    m = str(cfg.get("mode") or "auto").strip().lower()
    if m in ("api", "browser"):
        return m
    return "api" if str(cfg.get("api_token") or "").strip() else "browser"


def _workspace_url(cfg: dict | None = None) -> str:
    cfg = cfg if cfg is not None else _cfg()
    url = str(cfg.get("workspace_url") or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    return "https://www.notion.so"


def _paragraph_blocks(text: str) -> list[dict]:
    """Split text into Notion paragraph blocks (each <= 1900 chars)."""
    blocks: list[dict] = []
    for raw_line in (str(text or "").splitlines() or [""]):
        line = raw_line.strip()
        if not line:
            continue
        for i in range(0, len(line), 1900):
            blocks.append({
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": line[i:i + 1900]}}]
                },
            })
    return blocks[:100]


def _database_title_prop(token: str, db_id: str) -> str:
    """Detect the title column name of a Notion database (usually 'Name' or 'Title')."""
    try:
        r = requests.get(f"{_NOTION_API}/databases/{db_id}", headers=_headers(token), timeout=_TIMEOUT)
        if r.status_code == 200:
            props = (r.json() or {}).get("properties") or {}
            for pname, pmeta in props.items():
                if isinstance(pmeta, dict) and pmeta.get("type") == "title":
                    return pname
    except Exception:
        pass
    return "Name"


# ── Browser mode (notion.so without an API token) ────────────────────────────

def _open_context(p, headless: bool):
    _PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    for ch in ("chrome", None):
        try:
            kw = dict(user_data_dir=str(_PROFILE_DIR), headless=headless)
            if ch:
                kw["channel"] = ch
            return p.chromium.launch_persistent_context(**kw)
        except Exception:
            if ch is None:
                raise


def _is_login_page(page) -> bool:
    url = (page.url or "").lower()
    if any(k in url for k in ("/login", "/signin", "accounts.google.com", "notion.so/login", "auth")):
        return True
    try:
        info = page.evaluate("""() => {
            const body = (document.body && document.body.innerText || '').slice(0, 1200).toLowerCase();
            const hasSidebar = !!document.querySelector('.notion-sidebar-container, [aria-label*="New page" i], [data-testid*="new-page" i]');
            const topbar = (document.querySelector('.notion-topbar, header')?.innerText || '').toLowerCase();
            return { body, hasSidebar, topbar };
        }""") or {}
        body = info.get("body") or ""
        topbar = info.get("topbar") or ""
        if "continue with google" in body or ("log in" in body and "sign up" in body):
            return True
        if not info.get("hasSidebar") and ("log in" in topbar or "get notion free" in topbar or "try notion" in topbar):
            return True
    except Exception:
        pass
    return False


def _browser_wait_workspace(page, target_url: str) -> tuple[bool, str]:
    page.goto(target_url, wait_until="domcontentloaded", timeout=25_000)
    for _ in range(12):
        if _is_login_page(page):
            return False, (
                "Not signed into Notion in CROCK Chrome profile yet. "
                "Open PLUGINS -> SETTINGS & LOGIN -> NOTION -> click 'SIGN IN IN CHROME' and log in once."
            )
        try:
            ready = page.evaluate("""() => !!(
                document.querySelector('.notion-sidebar-container, .notion-frame, .notion-page-content, [aria-label*="New page" i]')
            )""")
            if ready:
                page.wait_for_timeout(1200)
                if _is_login_page(page):
                    return False, (
                        "Notion opened in read-only/logged-out view. "
                        "Click 'SIGN IN IN CHROME' in PLUGINS -> SETTINGS & LOGIN -> NOTION and log in once."
                    )
                return True, ""
        except Exception:
            pass
        page.wait_for_timeout(800)
    return False, "Could not verify the Notion workspace. Check the link and sign in again."


def _launch_browser_login() -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "Playwright is not installed (run: pip install playwright)."

    url = _workspace_url()

    def _worker():
        with _browser_lock:
            pw = None
            ctx = None
            try:
                pw = sync_playwright().start()
                ctx = _open_context(pw, headless=False)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                page.wait_for_timeout(3000)
                # Keep browser open up to 5 minutes until user signs in and closes or authenticated workspace loads
                deadline = time.monotonic() + 300
                saw_login = _is_login_page(page)
                while time.monotonic() < deadline:
                    try:
                        if not ctx.pages:
                            break
                        if _is_login_page(page):
                            saw_login = True
                        elif saw_login:
                            has_ws = page.evaluate("""() => !!document.querySelector('.notion-sidebar-container, [aria-label*="New page" i]')""")
                            if has_ws:
                                time.sleep(2.5)
                                break
                    except Exception:
                        break
                    time.sleep(1.5)
            except Exception as e:
                print(f"[NotionBrowser] login window error: {e}")
            finally:
                for obj in (ctx, pw):
                    try:
                        if obj is not None:
                            obj.close() if obj is ctx else obj.stop()
                    except Exception:
                        pass

    threading.Thread(target=_worker, daemon=True, name="notion-login").start()
    return True, "Opened Notion in Chrome. Sign in to your workspace, confirm your notes load, then close Chrome."


def _browser_save_note(title: str, content: str) -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "Playwright is not installed."

    title_text = (str(title or "").strip() or "CROCK Note")[:200]
    body_text = str(content or "").strip()
    url = _workspace_url()

    with _browser_lock:
        pw = None
        ctx = None
        try:
            pw = sync_playwright().start()
            ctx = _open_context(pw, headless=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ok_ws, err_ws = _browser_wait_workspace(page, url)
            if not ok_ws:
                return False, err_ws

            before_url = page.url
            # Open sidebar if collapsed so 'New page' is clickable
            try:
                sb_btn = page.locator('[aria-label*="Open sidebar" i]').first
                if sb_btn.is_visible(timeout=800):
                    sb_btn.click()
                    page.wait_for_timeout(600)
            except Exception:
                pass

            created = False
            for sel in (
                '[aria-label*="New page" i]',
                '[data-testid*="new-page" i]',
                'div[role="button"]:has-text("New page")',
                'button:has-text("New page")',
                '.notion-collection_view-block div[role="button"]:has-text("New")',
            ):
                try:
                    loc = page.locator(sel).first
                    if loc.is_visible(timeout=1500):
                        loc.click()
                        created = True
                        break
                except Exception:
                    continue

            page.wait_for_timeout(1500)
            if not created or page.url == before_url:
                base_host = "https://app.notion.com" if "app.notion.com" in url else "https://www.notion.so"
                page.goto(f"{base_host}/new", wait_until="domcontentloaded", timeout=20_000)
                page.wait_for_timeout(2000)
                if _is_login_page(page):
                    return False, "Not signed into Notion in Chrome profile. Click 'SIGN IN IN CHROME' in Settings first."

            title_focused = False
            for tsel in (
                'h1[contenteditable="true"]',
                '[placeholder="New page" i]',
                '[placeholder="Untitled" i]',
                '.notion-page-block [contenteditable="true"]',
            ):
                try:
                    tloc = page.locator(tsel).first
                    if tloc.is_visible(timeout=1500):
                        tloc.click()
                        title_focused = True
                        break
                except Exception:
                    continue

            if not title_focused:
                return False, (
                    "Could not open an editable Notion page in browser mode. "
                    "Click 'SIGN IN IN CHROME' in Settings and verify you can edit pages, or add a free API token in Advanced Options."
                )

            page.keyboard.insert_text(title_text)
            if body_text:
                page.keyboard.press("Enter")
                page.wait_for_timeout(400)
                for i, line in enumerate(body_text.splitlines()):
                    if i > 0:
                        page.keyboard.press("Enter")
                    if line.strip():
                        page.keyboard.insert_text(line)

            page.wait_for_timeout(2500)
            created_url = page.url
            try:
                page.reload(wait_until="domcontentloaded", timeout=20000)
                page.wait_for_function("""([title, content]) => {
                    const clean = s => s.replace(/\\s+/g, ' ').trim();
                    const heading = document.querySelector('main h1, .notion-frame h1');
                    const body = document.querySelector('.notion-page-content');
                    return heading && clean(heading.innerText) === clean(title)
                        && (!content || (body && clean(body.innerText).includes(clean(content))));
                }""", arg=[title_text, body_text], timeout=12000)
            except Exception:
                return False, f"Save unconfirmed. Check this page before retrying: {created_url}"

            return True, f"Saved '{title_text}' in Notion: {created_url}"
        except Exception as e:
            return False, f"Notion browser save failed: {e}"
        finally:
            for obj in (ctx, pw):
                try:
                    if obj is not None:
                        obj.close() if obj is ctx else obj.stop()
                except Exception:
                    pass


def _browser_append_note(title: str, content: str, page_url: str = "") -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "Playwright is not installed."

    body_text = str(content or "").strip()
    if not body_text:
        return False, "Nothing to append."
    target = page_url if str(page_url or "").startswith(("http://", "https://")) else _workspace_url()
    query = str(title or "").strip()

    with _browser_lock:
        pw = ctx = None
        try:
            pw = sync_playwright().start()
            ctx = _open_context(pw, headless=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ok_ws, err_ws = _browser_wait_workspace(page, target)
            if not ok_ws:
                return False, err_ws

            if query and query.lower() not in (page.title() or "").lower() and target == _workspace_url():
                page.keyboard.press("Control+k")
                page.wait_for_timeout(600)
                page.keyboard.insert_text(query)
                page.wait_for_timeout(1200)
                page.keyboard.press("Enter")
                page.wait_for_timeout(1800)

            content_area = page.locator('.notion-page-content [contenteditable="true"]').last
            if content_area.count() > 0:
                content_area.click()
            else:
                main_ed = page.locator('main [contenteditable="true"]').last
                if main_ed.count() == 0:
                    return False, "This Notion page is not editable in browser mode. Check 'SIGN IN IN CHROME'."
                main_ed.click()
            page.keyboard.press("End")
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)
            for i, line in enumerate(body_text.splitlines()):
                if i > 0:
                    page.keyboard.press("Enter")
                if line.strip():
                    page.keyboard.insert_text(line)

            page.wait_for_timeout(2500)
            first_line = next((ln.strip() for ln in body_text.splitlines() if ln.strip()), "")[:25]
            dom_text = (page.inner_text("body") or "")
            if first_line and first_line.lower() not in dom_text.lower():
                return False, "Could not verify the appended lines saved in Notion."
            return True, f"Appended note in Notion: {page.url}"
        except Exception as e:
            return False, f"Notion browser append failed: {e}"
        finally:
            for obj in (ctx, pw):
                try:
                    if obj is not None:
                        obj.close() if obj is ctx else obj.stop()
                except Exception:
                    pass


def _browser_read_or_search(query: str = "", page_url: str = "") -> tuple[bool, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "Playwright is not installed."

    target = page_url if str(page_url or "").startswith(("http://", "https://")) else _workspace_url()
    q = str(query or "").strip()

    with _browser_lock:
        pw = None
        ctx = None
        try:
            pw = sync_playwright().start()
            ctx = _open_context(pw, headless=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ok_ws, err_ws = _browser_wait_workspace(page, target)
            if not ok_ws:
                return False, err_ws

            if q and target == _workspace_url():
                page.keyboard.press("Control+k")
                page.wait_for_timeout(600)
                page.keyboard.insert_text(q)
                page.wait_for_timeout(1200)
                page.keyboard.press("Enter")
                page.wait_for_timeout(2000)

            page_title = (page.title() or "Notion Page").strip()
            text = ""
            for sel in (".notion-page-content", "main", '[role="main"]', "body"):
                try:
                    loc = page.locator(sel).first
                    if loc.count() > 0:
                        text = (loc.inner_text(timeout=3000) or "").strip()
                        if text:
                            break
                except Exception:
                    continue
            if not text:
                return False, "Could not read text from the Notion page."
            return True, f"{page_title}\nURL: {page.url}\n\n{text[:4000]}"
        except Exception as e:
            return False, f"Notion browser read failed: {e}"
        finally:
            for obj in (ctx, pw):
                try:
                    if obj is not None:
                        obj.close() if obj is ctx else obj.stop()
                except Exception:
                    pass


# ── API mode (official Notion REST API) ──────────────────────────────────────

def save_to_notion(title: str, content: str = "", database_id: str = "", parent_page_id: str = "") -> tuple[bool, str]:
    """Reusable helper (also used by whatsapp_tools) to create a Notion page."""
    cfg = _cfg()
    mode = _effective_mode(cfg)
    if mode == "browser":
        return _browser_save_note(title, content)

    token = str(cfg.get("api_token") or "").strip()
    if not token:
        return False, "Notion integration token is not set. Add it in SETUP -> PLUGIN SETTINGS -> NOTION, or switch Mode to 'browser'."

    db_id = _extract_notion_id(database_id or cfg.get("database_id") or "")
    page_id = _extract_notion_id(parent_page_id or cfg.get("parent_page_id") or "")
    if not db_id and not page_id:
        return False, "Open Notion settings, click Find my pages, choose a page and save."

    title_text = (str(title or "").strip() or "CROCK Note")[:200]
    children = _paragraph_blocks(content)

    if db_id:
        title_prop = _database_title_prop(token, db_id)
        payload = {
            "parent": {"database_id": db_id},
            "properties": {
                title_prop: {"title": [{"type": "text", "text": {"content": title_text}}]}
            },
        }
    else:
        payload = {
            "parent": {"page_id": page_id},
            "properties": {
                "title": {"title": [{"type": "text", "text": {"content": title_text}}]}
            },
        }
    if children:
        payload["children"] = children

    try:
        r = requests.post(f"{_NOTION_API}/pages", headers=_headers(token), json=payload, timeout=_TIMEOUT)
        if r.status_code in (200, 201):
            url = (r.json() or {}).get("url") or ""
            return True, f"Saved '{title_text}' to Notion." + (f" ({url})" if url else "")
        err = (r.json() or {}).get("message") or r.text[:200]
        return False, f"Notion API error ({r.status_code}): {err}"
    except Exception as e:
        return False, f"Notion request failed: {e}"


_task_page_lock = threading.Lock()


def _children(token, page_id):
    params = {"page_size": 100}
    while True:
        response = requests.get(f"{_NOTION_API}/blocks/{page_id}/children",
                                params=params, headers=_headers(token), timeout=_TIMEOUT)
        response.raise_for_status()
        data = response.json()
        yield from data["results"]
        if not data.get("has_more"):
            return
        params["start_cursor"] = data["next_cursor"]


def save_chat_tasks(contact, body):
    """Keep contact notes under the chosen page. Never search unrelated workspaces."""
    cfg = _cfg()
    title = f"{contact.strip()} Tasks"
    if _effective_mode(cfg) != "api" or cfg.get("database_id"):
        return save_to_notion(title=title, content=body)
    token = str(cfg.get("api_token") or "").strip()
    parent = _extract_notion_id(cfg.get("parent_page_id") or "")
    if not token or not parent:
        return False, "Choose a page in Notion settings and click Save."
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if not lines or sum((len(line)+1899)//1900 for line in lines) > 100:
        return False, "Select a smaller set of tasks."
    with _task_page_lock:
        try:
            matches = [block["id"] for block in _children(token, parent)
                       if block.get("type") == "child_page" and
                       block["child_page"]["title"].strip().casefold() == title.casefold()]
            if len(matches) > 1:
                return False, f"Two pages are named {title}. Rename one before saving."
            if not matches:
                return save_to_notion(title=title, content=body, parent_page_id=parent)
            page_id = matches[0]
            previous = []
            for block in _children(token, page_id):
                data = block.get(block.get("type")) or {}
                previous.append("".join(t.get("plain_text", "") for t in data.get("rich_text", [])))
            # Each task is rendered as From / Sent / Task. A later export can
            # contain old tasks mixed with new ones or a different group order.
            known = {tuple(previous[i:i+3]) for i, line in enumerate(previous)
                     if line.startswith("From: ")}
            additions = []
            heading = None
            for line in lines:
                if line.startswith("From: "):
                    entry = [line]
                elif line.startswith("Sent: "):
                    entry.append(line)
                elif line.startswith("Task: "):
                    entry.append(line)
                    if tuple(entry) not in known:
                        if heading:
                            additions.append(heading)
                            heading = None
                        additions.extend(entry)
                        known.add(tuple(entry))
                else:
                    heading = line
            if not additions:
                return True, f"Already saved in {title}. No duplicate added."
            ok, detail = _append_page(token, page_id, "\n".join(additions))
            return (True, f"Added tasks to {title}.") if ok else (False, detail)
        except Exception as exc:
            return False, f"Could not verify {title} ({type(exc).__name__}). Check Notion before retrying."


_TASK_SECTIONS = {
    "assigned_to_me": "Assigned to Me",
    "assigned_by_me": "I Assigned",
    "team": "Team Tasks",
    "review": "Needs Review",
}

_DIRECTION_LABELS = {
    "assigned_to_me": "Assigned to Me",
    "assigned_by_me": "I Assigned",
    "team": "Team",
    "review": "Needs Review",
}


def _rich_text(value: str) -> list[dict]:
    txt = str(value or "").strip()[:1900]
    if not txt:
        return []
    return [{"type": "text", "text": {"content": txt}}]


def _task_direction(item: dict) -> str:
    raw = str(item.get("direction") or "").strip().lower()
    if raw in _TASK_SECTIONS:
        return raw
    group = str(item.get("group") or "").strip().lower()
    if group == "task assigned to me":
        return "assigned_to_me"
    if group == "i delegated":
        return "assigned_by_me"
    if group == "assigned to the team":
        return "team"
    return "review"


def _ensure_child_page(token: str, parent_id: str, title: str) -> str:
    """Find or create a single child page under parent_id (case-insensitive title match)."""
    clean_title = (str(title or "").strip() or "Tasks")[:200]
    matches = [
        block["id"] for block in _children(token, parent_id)
        if block.get("type") == "child_page"
        and block["child_page"]["title"].strip().casefold() == clean_title.casefold()
    ]
    if len(matches) > 1:
        raise RuntimeError(f"Two Notion pages are named '{clean_title}'. Rename one before saving.")
    if matches:
        return matches[0]
    payload = {
        "parent": {"page_id": parent_id},
        "properties": {"title": {"title": [{"type": "text", "text": {"content": clean_title}}]}},
    }
    r = requests.post(f"{_NOTION_API}/pages", headers=_headers(token), json=payload, timeout=_TIMEOUT)
    if r.status_code not in (200, 201):
        err = (r.json() or {}).get("message") or r.text[:200]
        raise RuntimeError(f"Could not create page '{clean_title}' (HTTP {r.status_code}): {err}")
    return r.json()["id"]


def _ensure_person_task_db(token: str, person_page_id: str, db_title: str) -> str:
    """Find or create an inline Notion database (table) inside a person's page."""
    clean_title = (str(db_title or "").strip() or "Tasks")[:200]
    matches = [
        block["id"] for block in _children(token, person_page_id)
        if block.get("type") == "child_database"
        and (block.get("child_database") or {}).get("title", "").strip().casefold() == clean_title.casefold()
    ]
    if len(matches) > 1:
        raise RuntimeError(f"Two task tables are named '{clean_title}'. Rename one before saving.")
    if matches:
        return matches[0]
    payload = {
        "parent": {"type": "page_id", "page_id": person_page_id},
        "is_inline": True,
        "title": [{"type": "text", "text": {"content": clean_title}}],
        "properties": {
            "Task": {"title": {}},
            "Person": {"rich_text": {}},
            "Chat / Group": {"rich_text": {}},
            "Direction": {
                "select": {
                    "options": [
                        {"name": "Assigned to Me", "color": "blue"},
                        {"name": "I Assigned", "color": "green"},
                        {"name": "Team", "color": "purple"},
                        {"name": "Needs Review", "color": "yellow"},
                    ]
                }
            },
            "Deadline": {"date": {}},
            "Due Text": {"rich_text": {}},
            "Sent": {"rich_text": {}},
            "Status": {
                "select": {
                    "options": [
                        {"name": "Pending", "color": "orange"},
                        {"name": "Done", "color": "green"},
                        {"name": "Needs Review", "color": "yellow"},
                    ]
                }
            },
            "Reminder": {"rich_text": {}},
            "Task ID": {"rich_text": {}},
        },
    }
    r = requests.post(f"{_NOTION_API}/databases", headers=_headers(token), json=payload, timeout=_TIMEOUT)
    if r.status_code not in (200, 201):
        err = (r.json() or {}).get("message") or r.text[:200]
        raise RuntimeError(f"Could not create task table '{clean_title}' (HTTP {r.status_code}): {err}")
    return r.json()["id"]


def _db_has_task_id(token: str, db_id: str, task_id: str) -> bool:
    r = requests.post(
        f"{_NOTION_API}/databases/{db_id}/query",
        headers=_headers(token),
        json={"filter": {"property": "Task ID", "rich_text": {"equals": task_id}}, "page_size": 1},
        timeout=_TIMEOUT,
    )
    if r.status_code != 200:
        err = (r.json() or {}).get("message") or r.text[:200]
        raise RuntimeError(f"Could not check existing tasks (HTTP {r.status_code}): {err}")
    return bool((r.json() or {}).get("results"))


def _deadline_iso_start(due_iso: str) -> Optional[str]:
    from datetime import datetime
    raw = str(due_iso or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw, fmt)
            if fmt == "%Y-%m-%d":
                return dt.strftime("%Y-%m-%d")
            return dt.astimezone().isoformat()
        except ValueError:
            continue
    return None


def _insert_task_row(token: str, db_id: str, task_id: str, item: dict, reminder_label: str = "") -> str:
    direction = _task_direction(item)
    person = str(item.get("person") or item.get("contact") or "Unknown").strip()[:100]
    chat = str(item.get("contact") or "").strip()[:100]
    task_text = (str(item.get("task") or "").strip() or "Untitled task")[:200]
    due_text = str(item.get("due") or "").strip()
    due_iso = str(item.get("due_iso") or "").strip()
    sent_text = str(item.get("sent") or "").strip()
    status_name = "Needs Review" if direction == "review" else "Pending"

    props: dict = {
        "Task": {"title": _rich_text(task_text)},
        "Person": {"rich_text": _rich_text(person)},
        "Chat / Group": {"rich_text": _rich_text(chat)},
        "Direction": {"select": {"name": _DIRECTION_LABELS.get(direction, "Needs Review")}},
        "Due Text": {"rich_text": _rich_text(due_text or due_iso)},
        "Sent": {"rich_text": _rich_text(sent_text)},
        "Status": {"select": {"name": status_name}},
        "Reminder": {"rich_text": _rich_text(reminder_label or "—")},
        "Task ID": {"rich_text": _rich_text(task_id)},
    }
    start = _deadline_iso_start(due_iso or due_text)
    if start:
        props["Deadline"] = {"date": {"start": start}}

    payload = {"parent": {"database_id": db_id}, "properties": props}
    r = requests.post(f"{_NOTION_API}/pages", headers=_headers(token), json=payload, timeout=_TIMEOUT)
    if r.status_code not in (200, 201):
        err = (r.json() or {}).get("message") or r.text[:200]
        raise RuntimeError(f"Could not add task row (HTTP {r.status_code}): {err}")
    return (r.json() or {}).get("id", "")


def update_task_reminder_label(row_page_id: str, label: str) -> bool:
    """Update the Reminder column on an already-created Notion task row."""
    cfg = _cfg()
    token = str(cfg.get("api_token") or "").strip()
    if _effective_mode(cfg) != "api" or not token or not row_page_id:
        return False
    try:
        r = requests.patch(
            f"{_NOTION_API}/pages/{row_page_id}",
            headers=_headers(token),
            json={"properties": {"Reminder": {"rich_text": _rich_text(label or "—")}}},
            timeout=_TIMEOUT,
        )
        return r.status_code == 200
    except Exception:
        return False


def save_structured_tasks(contact: str, body: str, records: list, *, reminder_labels: dict | None = None) -> tuple[bool, str, dict[str, str]]:
    """Save tasks under 'Assigned to Me' / 'I Assigned' -> <Person> -> inline Notion database table."""
    cfg = _cfg()
    if _effective_mode(cfg) != "api" or cfg.get("database_id") or not records:
        ok, msg = save_chat_tasks(contact, body)
        if _effective_mode(cfg) != "api" and ok:
            msg += " (Switch Notion to API token mode for per-person tables.)"
        return ok, msg, {}
    token = str(cfg.get("api_token") or "").strip()
    parent = _extract_notion_id(cfg.get("parent_page_id") or "")
    if not token or not parent:
        return False, "Choose a page in Notion settings and click Save.", {}

    labels = reminder_labels or {}
    row_ids: dict[str, str] = {}
    section_cache: dict[str, str] = {}
    person_cache: dict[tuple[str, str], str] = {}
    added_by_bucket: dict[str, int] = {}
    skipped = 0

    with _task_page_lock:
        try:
            for entry in records:
                key, item = entry[0], entry[1]
                direction = _task_direction(item)
                section_title = _TASK_SECTIONS[direction]
                person = str(item.get("person") or item.get("contact") or contact or "Unknown").strip()[:100]
                if not person:
                    person = "Unknown"

                section_id = section_cache.get(section_title)
                if not section_id:
                    section_id = _ensure_child_page(token, parent, section_title)
                    section_cache[section_title] = section_id

                cache_key = (section_title.casefold(), person.casefold())
                db_id = person_cache.get(cache_key)
                if not db_id:
                    person_page_id = _ensure_child_page(token, section_id, person)
                    db_id = _ensure_person_task_db(token, person_page_id, f"{person} Tasks")
                    person_cache[cache_key] = db_id

                if _db_has_task_id(token, db_id, key):
                    skipped += 1
                    continue

                row_id = _insert_task_row(token, db_id, key, item, labels.get(key, "—"))
                if row_id:
                    row_ids[key] = row_id
                bucket = f"{section_title} → {person}"
                added_by_bucket[bucket] = added_by_bucket.get(bucket, 0) + 1
        except Exception as exc:
            return False, f"Could not save structured tasks ({exc}). Check Notion before retrying.", row_ids

    if not added_by_bucket:
        return True, f"Already saved in Notion tables ({skipped} duplicate skipped).", row_ids
    summary = ", ".join(f"{name} (+{count})" for name, count in added_by_bucket.items())
    return True, f"Saved to Notion: {summary}.", row_ids


def _extract_obj_title(obj: dict) -> str:
    if obj.get("object") == "database":
        parts = obj.get("title") or []
        return "".join(p.get("plain_text", "") for p in parts).strip()
    props = obj.get("properties") or {}
    for meta in props.values():
        if isinstance(meta, dict) and meta.get("type") == "title":
            return "".join(p.get("plain_text", "") for p in (meta.get("title") or [])).strip()
    return ""


def shared_pages(token):
    """Read accessible page names without creating or changing any content."""
    payload = {"filter": {"property": "object", "value": "page"}, "page_size": 100}
    pages = {}
    for _ in range(10):
        response = requests.post(f"{_NOTION_API}/search", headers=_headers(token),
                                 json=payload, timeout=10)
        if response.status_code == 401:
            return [], "Check your API token in step 1."
        if response.status_code != 200:
            return [], "Could not list pages. Check your connection and try again."
        data = response.json()
        for obj in data.get("results", []):
            if obj.get("id") and not obj.get("archived") and not obj.get("in_trash"):
                pages[obj["id"]] = _extract_obj_title(obj) or "Untitled"
        if not data.get("has_more") or not data.get("next_cursor"):
            break
        payload["start_cursor"] = data["next_cursor"]
    if not pages:
        return [], ("In Notion, open a page. Click ... then Connections and add your CROCK connection. "
                    "Wait a moment and click Find my pages again.")
    from collections import Counter
    counts = Counter(pages.values())
    return sorted([(name if counts[name] == 1 else f"{name} ({pid[-6:]})", pid)
                   for pid, name in pages.items()], key=lambda item: item[0].casefold()), ""


def _search_notion(token: str, query: str, limit: int = 8) -> tuple[bool, list[dict] | str]:
    payload: dict = {"page_size": max(1, min(20, limit))}
    if query:
        payload["query"] = query
    try:
        r = requests.post(f"{_NOTION_API}/search", headers=_headers(token), json=payload, timeout=_TIMEOUT)
        if r.status_code != 200:
            err = (r.json() or {}).get("message") or r.text[:200]
            return False, f"Notion search failed ({r.status_code}): {err}"
        items = []
        for obj in (r.json() or {}).get("results") or []:
            oid = obj.get("id", "")
            otype = obj.get("object", "")
            title = _extract_obj_title(obj) or "(untitled)"
            items.append({"id": oid, "type": otype, "title": title, "url": obj.get("url", "")})
        return True, items
    except Exception as e:
        return False, f"Notion search failed: {e}"


def _read_page(token: str, page_id: str) -> tuple[bool, str]:
    pid = _extract_notion_id(page_id)
    if not pid:
        return False, "Provide a Notion page ID or URL."
    try:
        pr = requests.get(f"{_NOTION_API}/pages/{pid}", headers=_headers(token), timeout=_TIMEOUT)
        title = _extract_obj_title(pr.json()) if pr.status_code == 200 else pid
        br = requests.get(f"{_NOTION_API}/blocks/{pid}/children?page_size=50", headers=_headers(token), timeout=_TIMEOUT)
        if br.status_code != 200:
            err = (br.json() or {}).get("message") or br.text[:200]
            return False, f"Could not read page ({br.status_code}): {err}"
        lines = []
        for blk in (br.json() or {}).get("results") or []:
            btype = blk.get("type", "")
            body = blk.get(btype) or {}
            rt = body.get("rich_text") or []
            txt = "".join(t.get("plain_text", "") for t in rt).strip()
            if txt:
                prefix = "- " if "list" in btype else ""
                lines.append(f"{prefix}{txt}")
        text = "\n".join(lines) or "(page has no text blocks)"
        return True, f"{title}\n\n{text}"
    except Exception as e:
        return False, f"Notion read failed: {e}"


def _append_page(token: str, page_id: str, content: str) -> tuple[bool, str]:
    pid = _extract_notion_id(page_id)
    if not pid:
        return False, "Provide a Notion page ID or URL to append to."
    blocks = _paragraph_blocks(content)
    if not blocks:
        return False, "Nothing to append — content is empty."
    try:
        r = requests.patch(
            f"{_NOTION_API}/blocks/{pid}/children",
            headers=_headers(token),
            json={"children": blocks},
            timeout=_TIMEOUT,
        )
        if r.status_code == 200:
            return True, "Appended note to Notion page."
        err = (r.json() or {}).get("message") or r.text[:200]
        return False, f"Append failed ({r.status_code}): {err}"
    except Exception as e:
        return False, f"Notion append failed: {e}"


def _test_connection(values: dict) -> tuple[bool, str]:
    mode = _effective_mode(values)
    if mode == "browser":
        try:
            import importlib.util
            if importlib.util.find_spec("playwright") is None:
                return False, "Browser mode needs Playwright (pip install playwright)."
        except Exception:
            return False, "Playwright unavailable."
        from playwright.sync_api import sync_playwright
        if not _browser_lock.acquire(blocking=False):
            return False, "Notion is busy. Finish login and close its window, then retry."
        try:
            with sync_playwright() as pw:
                ctx = _open_context(pw, headless=True)
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    ok, reason = _browser_wait_workspace(page, _workspace_url(values))
                    if not ok:
                        return False, reason
                    page.locator('.notion-sidebar-container, [data-testid="new-page"], [aria-label*="New page" i]').first.wait_for(state="visible", timeout=5000)
                    return True, "Signed-in Notion workspace opened in background. Write access untested."
                finally:
                    ctx.close()
        except Exception as exc:
            return False, f"Cannot verify Notion login ({type(exc).__name__}). Check workspace access and sign in again."
        finally:
            _browser_lock.release()

    token = str(values.get("api_token") or "").strip()
    if not token:
        return False, "Enter your Notion integration token (or switch Mode to 'browser')."
    try:
        r = requests.get(f"{_NOTION_API}/users/me", headers=_headers(token), timeout=10)
        if r.status_code != 200:
            err = (r.json() or {}).get("message") or f"HTTP {r.status_code}"
            return False, f"Auth failed: {err}"
        bot_name = (r.json() or {}).get("name") or "Notion Bot"
        db_id = _extract_notion_id(values.get("database_id") or "")
        if db_id:
            dr = requests.get(f"{_NOTION_API}/databases/{db_id}", headers=_headers(token), timeout=10)
            if dr.status_code != 200:
                return False, f"Check the database link and add {bot_name} under Connections in its menu (HTTP {dr.status_code})."
        parent = _extract_notion_id(values.get("parent_page_id") or "")
        if not db_id:
            if not parent:
                return False, "Token accepted. Click Find my pages and choose a page."
            page = requests.get(f"{_NOTION_API}/pages/{parent}", headers=_headers(token), timeout=10)
            if page.status_code in (403, 404):
                return False, (f"Token works. Open the page in Notion. Click ... > Connections and add {bot_name}. "
                               "Then test again. If it is already connected, check the workspace and page link.")
            if page.status_code != 200:
                return False, f"Notion could not check this page (HTTP {page.status_code}). Try again later."
        return True, f"API connected as {bot_name} ✓"
    except Exception as e:
        return False, f"Connection error: {e}"


def _login_browser_action(values: dict) -> tuple[bool, str]:
    ok, msg = _launch_browser_login()
    return ok, msg


PLUGIN_SETTINGS = {
    "namespace": "notion",
    "title": "NOTION",
    "fields": [
        {
            "key": "mode",
            "type": "choice",
            "label": "Connection method",
            "options": ["auto", "browser", "api"],
            "default": "auto",
        },
        {
            "key": "workspace_url",
            "type": "text",
            "label": "Notion Workspace URL (optional, Chrome mode)",
            "default": "https://www.notion.so",
            "placeholder": "https://www.notion.so/...",
            "advanced": True,
        },
        {
            "key": "api_token",
            "type": "password",
            "label": "1   API token",
            "placeholder": "ntn_... or secret_...",
            "advanced": True,
        },
        {
            "key": "database_id",
            "type": "text",
            "label": "Database link",
            "placeholder": "Paste your database link here",
            "advanced": True,
        },
        {
            "key": "parent_page_id",
            "type": "text",
            "label": "Page link",
            "placeholder": "Paste your Notion page link here",
            "advanced": True,
        },
        {
            "key": "task_layout",
            "type": "choice",
            "label": "WhatsApp task layout",
            "options": ["per_person_tables", "per_chat"],
            "default": "per_person_tables",
        },
    ],
    "actions": [
        {"label": "SIGN IN IN CHROME", "run": _login_browser_action},
        {"label": "TEST CONNECTION", "run": _test_connection},
    ],
    "action": {"label": "TEST NOTION CONNECTION", "run": _test_connection},
}

PLUGIN = {
    "name": "notion",
    "description": (
        "Read, search, create, append Notion notes/pages (via API or Chrome/browser without a token), "
        "sync today's activity summary to Notion, or send a Notion page directly to a WhatsApp contact. "
        "Actions: save_note | append | search | read | sync_today | send_to_whatsapp | login."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "save_note | append | search | read | sync_today | send_to_whatsapp | login",
            },
            "title": {
                "type": "STRING",
                "description": "Note or page title (for save_note, read, search, or send_to_whatsapp)",
            },
            "content": {
                "type": "STRING",
                "description": "Body text to save or append",
            },
            "page_id": {
                "type": "STRING",
                "description": "Notion page ID or URL (for read, append, or send_to_whatsapp)",
            },
            "query": {
                "type": "STRING",
                "description": "Search query (for search)",
            },
            "to": {
                "type": "STRING",
                "description": "WhatsApp contact name or phone number (for send_to_whatsapp)",
            },
        },
        "required": [],
    },
}


def _read_for_any_mode(p: dict, cfg: dict) -> tuple[bool, str]:
    mode = _effective_mode(cfg)
    if mode == "browser":
        return _browser_read_or_search(
            query=str(p.get("query") or p.get("title") or "").strip(),
            page_url=str(p.get("page_id") or "").strip(),
        )
    token = str(cfg.get("api_token") or "").strip()
    pid = str(p.get("page_id") or "").strip()
    if not pid and (p.get("title") or p.get("query")):
        ok, res = _search_notion(token, str(p.get("title") or p.get("query")), limit=3)
        if not ok:
            return False, str(res)
        if not res:
            return False, ("No matching Notion page found. Nothing saved. For WhatsApp tasks, "
                           "use whatsapp_tools chat_to_notion with the contact and saved destination.")
        pid = res[0]["id"]
    if not pid and p.get("action") == "read":
        pid = str(cfg.get("parent_page_id") or "").strip()
    return _read_page(token, pid)


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "save_note").strip().lower()
    cfg = _cfg()
    mode = _effective_mode(cfg)
    token = str(cfg.get("api_token") or "").strip()

    try:
        if action == "login":
            ok, msg = _launch_browser_login()
            if ok and player:
                player.write_log(f"CROCK: {msg}")
            return msg

        if action in ("save", "save_note", "create", "note"):
            note_title = str(p.get("title") or "CROCK Note")
            note_body = str(p.get("content") or "")
            ok, msg = save_to_notion(title=note_title, content=note_body)
            if ok and player:
                player.write_log(f"CROCK: {msg}")
                player.show_content(f"NOTION — {note_title}", f"{msg}\n\n{note_body}")
            return msg

        if action == "sync_today":
            from memory.daily_log import format_today_text, get_today_summary
            summary = get_today_summary()
            text = format_today_text(summary)
            note_title = f"Daily Activity Summary — {summary['date']}"
            ok, msg = save_to_notion(title=note_title, content=text)
            if ok and player:
                player.write_log(f"CROCK: {msg}")
                player.show_content(f"NOTION — {note_title}", f"{msg}\n\n{text}")
            return msg

        if action == "send_to_whatsapp":
            to = str(p.get("to") or "").strip()
            if not to:
                return "Specify who to send the Notion note to on WhatsApp ('to' contact name or number)."
            ok, text = _read_for_any_mode(p, cfg)
            if not ok:
                return text
            if player:
                player.show_content("NOTION -> WHATSAPP", text)
            from plugins.whatsapp_tools import _send_auto
            return _send_auto(to, text[:2000])

        if action == "search":
            query = str(p.get("query") or p.get("title") or "").strip()
            if mode == "browser":
                ok, text = _browser_read_or_search(query=query)
                if ok and player:
                    player.show_content(f"NOTION — {query or 'WORKSPACE'}", text)
                return text[:400] if ok else text
            ok, res = _search_notion(token, query)
            if not ok:
                return str(res)
            items = res if isinstance(res, list) else []
            if not items:
                return f"No Notion pages found matching '{query}'." if query else "No Notion pages shared with this integration yet."
            lines = [f"• [{it['type']}] {it['title']} ({it['id']})" for it in items]
            rendered = "\n".join(lines)
            if player:
                player.show_content(f"NOTION — {query or 'PAGES'}", rendered)
            return f"Found {len(items)} Notion item(s). Top match: {items[0]['title']}."

        if action == "read":
            ok, text = _read_for_any_mode(p, cfg)
            if ok and player:
                player.show_content("NOTION PAGE", text)
            return text[:400] if ok else text

        if action == "append":
            if mode == "browser":
                ok, msg = _browser_append_note(
                    title=str(p.get("title") or "").strip(),
                    content=str(p.get("content") or ""),
                    page_url=str(p.get("page_id") or "").strip(),
                )
                if ok and player:
                    player.write_log(f"CROCK: {msg}")
                    player.show_content("NOTION APPENDED", f"{msg}\n\n{p.get('content') or ''}")
                return msg
            pid = str(p.get("page_id") or "").strip()
            if not pid and p.get("title"):
                ok, res = _search_notion(token, str(p.get("title")), limit=3)
                if ok and isinstance(res, list) and res:
                    pid = res[0]["id"]
            ok, msg = _append_page(token, pid, str(p.get("content") or ""))
            if ok and player:
                player.write_log(f"CROCK: {msg}")
            return msg

        return f"Unknown Notion action '{action}'. Use: save_note, append, search, read, sync_today, send_to_whatsapp, or login."
    except Exception as e:
        return f"Notion plugin error: {e}"
