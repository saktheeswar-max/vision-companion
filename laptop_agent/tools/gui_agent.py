from __future__ import annotations

import ctypes
import sys
from typing import Any, Dict, List

_BLOCKED_HOTKEYS = {
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"alt", "f4"}),
    frozenset({"win", "l"}),
}


def get_active_window_title() -> str:
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def gui_screen_info() -> Dict[str, Any]:
    try:
        import pyautogui

        size = pyautogui.size()
        return {
            "ok": True,
            "width": int(size.width),
            "height": int(size.height),
            "active_window": get_active_window_title(),
        }
    except Exception as exc:
        return {
            "ok": False,
            "active_window": get_active_window_title(),
            "message": f"GUI screen info unavailable: {exc}",
        }


def gui_type_text(text: str, press_enter: bool = False) -> Dict[str, Any]:
    if not text:
        return {"ok": False, "message": "Empty text."}
    try:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.write(text, interval=0.015)
        if press_enter:
            pyautogui.press("enter")
        return {
            "ok": True,
            "typed_chars": len(text),
            "press_enter": press_enter,
            "active_window": get_active_window_title(),
        }
    except Exception as exc:
        return {"ok": False, "message": f"GUI typing failed: {exc}"}


def gui_hotkey(keys: List[str]) -> Dict[str, Any]:
    norm = [k.strip().lower() for k in (keys or []) if k.strip()]
    if not norm:
        return {"ok": False, "message": "No keys specified."}
    if frozenset(norm) in _BLOCKED_HOTKEYS:
        return {"ok": False, "blocked": True, "message": f"Blocked sensitive hotkey: {'+'.join(norm)}"}
    try:
        import pyautogui

        pyautogui.FAILSAFE = True
        pyautogui.hotkey(*norm)
        return {"ok": True, "keys": norm, "active_window": get_active_window_title()}
    except Exception as exc:
        return {"ok": False, "message": f"Hotkey failed: {exc}"}
