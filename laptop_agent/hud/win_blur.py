from __future__ import annotations

import ctypes
import os
import sys


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.POINTER(_ACCENT_POLICY)),
        ("SizeOfData", ctypes.c_size_t),
    ]


ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
WCA_ACCENT_POLICY = 19


def enable_acrylic_blur(hwnd: int, accent_color: int = 0xCC120B06) -> bool:
    """Apply real-time Windows DWM Acrylic / BlurBehind glass blur to a window handle.

    Safe no-op on non-Windows platforms or headless Qt offscreen sessions.
    """
    if sys.platform != "win32":
        return False
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return False
    if not hwnd:
        return False

    try:
        user32 = ctypes.windll.user32
        set_attr = getattr(user32, "SetWindowCompositionAttribute", None)
        if set_attr is None:
            return False

        for state in (ACCENT_ENABLE_ACRYLICBLURBEHIND, ACCENT_ENABLE_BLURBEHIND):
            accent = _ACCENT_POLICY()
            accent.AccentState = state
            accent.AccentFlags = 2
            accent.GradientColor = accent_color  # AABBGGRR tint
            accent.AnimationId = 0

            data = _WINDOWCOMPOSITIONATTRIBDATA()
            data.Attribute = WCA_ACCENT_POLICY
            data.Data = ctypes.pointer(accent)
            data.SizeOfData = ctypes.sizeof(accent)

            res = set_attr(ctypes.c_void_p(int(hwnd)), ctypes.byref(data))
            if res != 0:
                return True
    except Exception:
        return False
    return False
