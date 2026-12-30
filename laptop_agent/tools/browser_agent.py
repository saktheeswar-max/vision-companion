from __future__ import annotations

import concurrent.futures
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, Optional

PROFILE_DIR = Path(r"D:\Vision-personal companion\data\browser_profile")

_BLOCKED_SECURITY_TARGETS = (
    "captcha",
    "recaptcha",
    "hcaptcha",
    "turnstile",
    "verify you are human",
    "i am not a robot",
    "security key",
    "passkey",
    "use your phone",
    "two-factor",
    "2fa",
    "otp",
)


def _is_blocked_target(text: str) -> bool:
    lower = (text or "").strip().lower()
    return any(tok in lower for tok in _BLOCKED_SECURITY_TARGETS)


class _BrowserWorker:
    """Runs Playwright strictly on one dedicated thread with a persistent Chrome/Edge profile."""

    def __init__(self, profile_dir: Path = PROFILE_DIR) -> None:
        self.profile_dir = profile_dir
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="vision-pw")
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        self._lock = threading.Lock()

    def _ensure_page(self) -> Any:
        if self._page is not None:
            try:
                _ = self._page.url
                return self._page
            except Exception:
                self._page = None
                self._context = None

        from playwright.sync_api import sync_playwright

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        if self._pw is None:
            self._pw = sync_playwright().start()

        last_exc: Exception | None = None
        for channel in ("chrome", "msedge"):
            try:
                self._context = self._pw.chromium.launch_persistent_context(
                    user_data_dir=str(self.profile_dir),
                    channel=channel,
                    headless=False,
                    no_viewport=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
                return self._page
            except Exception as exc:
                last_exc = exc
                continue
        raise RuntimeError(f"Could not launch Chrome or Edge via Playwright: {last_exc}")

    def run(self, fn: Callable[[Any], Dict[str, Any]], timeout: float = 40.0) -> Dict[str, Any]:
        def task() -> Dict[str, Any]:
            page = self._ensure_page()
            return fn(page)

        with self._lock:
            fut = self._executor.submit(task)
            try:
                return fut.result(timeout=timeout)
            except concurrent.futures.TimeoutError:
                return {"ok": False, "timeout": True, "message": f"Browser action timed out after {timeout:.0f}s."}
            except Exception as exc:
                return {"ok": False, "message": f"Browser error: {exc}"}


_WORKER: Optional[_BrowserWorker] = None


def _get_worker() -> _BrowserWorker:
    global _WORKER
    if _WORKER is None:
        _WORKER = _BrowserWorker()
    return _WORKER


def browser_open(url: str) -> Dict[str, Any]:
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        clean = "https://" + clean

    def _op(page: Any) -> Dict[str, Any]:
        page.goto(clean, wait_until="domcontentloaded", timeout=25000)
        return {"ok": True, "url": page.url, "title": page.title()}

    return _get_worker().run(_op)


def browser_search(query: str) -> Dict[str, Any]:
    q = query.strip()
    if not q:
        return {"ok": False, "message": "Empty search query."}
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(q)
    return browser_open(url)


def browser_click(target: str) -> Dict[str, Any]:
    clean = target.strip()
    if not clean:
        return {"ok": False, "message": "Empty click target."}
    if _is_blocked_target(clean):
        return {
            "ok": False,
            "requires_user_action": True,
            "message": (
                f"Security guardrail: I paused before clicking '{clean}'. "
                "Please complete CAPTCHA, passkey, 2FA, or security-key prompts yourself in the open browser window."
            ),
        }

    def _op(page: Any) -> Dict[str, Any]:
        # Try accessible button/link name first, then visible text, then CSS selector
        for locator_fn in (
            lambda: page.get_by_role("button", name=clean).first,
            lambda: page.get_by_role("link", name=clean).first,
            lambda: page.get_by_text(clean, exact=False).first,
            lambda: page.locator(clean).first,
        ):
            try:
                loc = locator_fn()
                if loc.count() > 0:
                    loc.click(timeout=6000)
                    return {"ok": True, "clicked": clean, "url": page.url, "title": page.title()}
            except Exception:
                continue
        return {"ok": False, "message": f"Could not find clickable element matching '{clean}' on {page.url}."}

    return _get_worker().run(_op)


def browser_type(target: str, text: str, press_enter: bool = False) -> Dict[str, Any]:
    clean_target = target.strip()
    if _is_blocked_target(clean_target):
        return {
            "ok": False,
            "requires_user_action": True,
            "message": "Security guardrail: Please type passwords, OTPs, or security keys directly yourself.",
        }

    def _op(page: Any) -> Dict[str, Any]:
        for locator_fn in (
            lambda: page.get_by_placeholder(clean_target).first,
            lambda: page.get_by_label(clean_target).first,
            lambda: page.get_by_role("textbox", name=clean_target).first,
            lambda: page.locator(clean_target).first,
        ):
            try:
                loc = locator_fn()
                if loc.count() > 0:
                    loc.click(timeout=5000)
                    loc.fill(text, timeout=5000)
                    if press_enter:
                        loc.press("Enter")
                    return {"ok": True, "typed_into": clean_target, "press_enter": press_enter, "url": page.url}
            except Exception:
                continue
        return {"ok": False, "message": f"Could not find input field matching '{clean_target}'."}

    return _get_worker().run(_op)


def browser_read_page(max_chars: int = 5000) -> Dict[str, Any]:
    def _op(page: Any) -> Dict[str, Any]:
        text = page.evaluate("() => (document.body && document.body.innerText) || ''") or ""
        compact = " ".join(text.split())
        return {
            "ok": True,
            "url": page.url,
            "title": page.title(),
            "content": compact[:max_chars],
        }

    return _get_worker().run(_op)


def whatsapp_send(contact: str, message: str, confirmed: bool = False) -> Dict[str, Any]:
    """Open WhatsApp Web, select a chat, draft the message, and send ONLY when confirmed=True."""
    clean_contact = contact.strip()
    clean_msg = message.strip()
    if not clean_contact or not clean_msg:
        return {"ok": False, "message": "Both contact name and message are required."}

    def _op(page: Any) -> Dict[str, Any]:
        if "web.whatsapp.com" not in (page.url or ""):
            page.goto("https://web.whatsapp.com", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3500)

        # Detect if WhatsApp Web still needs QR code / security verification
        body_text = (page.evaluate("() => (document.body && document.body.innerText) || ''") or "").lower()
        if "link with phone number" in body_text or "scan the qr code" in body_text or "use whatsapp on your phone" in body_text:
            return {
                "ok": False,
                "requires_user_action": True,
                "message": (
                    "WhatsApp Web is open and waiting for your one-time QR login / security verification. "
                    "Please scan the QR code or approve the prompt in the browser window, then ask me again."
                ),
            }

        # Find chat search box
        search_box = page.locator('div[contenteditable="true"][data-tab="3"]').first
        if search_box.count() == 0:
            search_box = page.get_by_role("textbox").first
        search_box.click(timeout=6000)
        page.keyboard.press("Control+A")
        page.keyboard.type(clean_contact, delay=25)
        page.wait_for_timeout(1200)

        # Click matching chat result
        chat_row = page.locator(f'span[title*="{clean_contact}" i]').first
        if chat_row.count() == 0:
            chat_row = page.get_by_text(clean_contact, exact=False).first
        if chat_row.count() == 0:
            return {"ok": False, "message": f"Could not find WhatsApp chat matching '{clean_contact}'."}
        chat_row.click(timeout=6000)
        page.wait_for_timeout(800)

        # Focus message composer
        msg_box = page.locator('footer div[contenteditable="true"]').first
        if msg_box.count() == 0:
            msg_box = page.locator('div[contenteditable="true"][data-tab="10"]').first
        msg_box.click(timeout=6000)
        page.keyboard.type(clean_msg, delay=18)

        if not confirmed:
            return {
                "ok": True,
                "sent": False,
                "requires_confirmation": True,
                "contact": clean_contact,
                "message": (
                    f"Drafted WhatsApp message to {clean_contact}: \"{clean_msg}\". "
                    "Say 'confirm send' (or call whatsapp_send with confirmed=True) to send it."
                ),
            }

        page.keyboard.press("Enter")
        return {
            "ok": True,
            "sent": True,
            "contact": clean_contact,
            "message": f"Sent WhatsApp message to {clean_contact}: \"{clean_msg}\".",
        }

    return _get_worker().run(_op, timeout=50.0)
