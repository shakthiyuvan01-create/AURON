"""What window is the user looking at?

AURON uses this to resolve "this", "here" and "what I'm reading": the system
prompt gets one line naming the front window, and the focus timer glances at
it. Windows, and macOS through System Events (the title needs Accessibility
permission there); on other systems every function returns an empty result.
"""
from __future__ import annotations

import ctypes
import io
import sys
from ctypes import wintypes
from typing import Any

if sys.platform == "win32":
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
else:  # pragma: no cover - AURON's desktop app is Windows-only
    _u32 = None

_MIN_CAPTURE_SIDE = 10


def _title(hwnd) -> str:
    n = _u32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _u32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value.strip()


def _program(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return ""


def foreground_window() -> dict[str, Any]:
    """{"title", "process", "pid", "bbox"} for the front window, or {}."""
    if sys.platform == "darwin":
        return _mac_foreground()
    if _u32 is None:
        return {}
    try:
        hwnd = _u32.GetForegroundWindow()
        if not hwnd:
            return {}
        pid = wintypes.DWORD(0)
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        r = wintypes.RECT()
        _u32.GetWindowRect(hwnd, ctypes.byref(r))
    except OSError:
        return {}
    return {
        "title": _title(hwnd),
        "process": _program(pid.value),
        "pid": pid.value,
        "bbox": (r.left, r.top, r.right, r.bottom),
    }


_mac_cache: tuple[float, dict[str, Any]] = (0.0, {})


def _mac_foreground() -> dict[str, Any]:
    """App name and window title on macOS (cached for a moment: osascript is slow)."""
    import time
    global _mac_cache
    now = time.monotonic()
    if now - _mac_cache[0] < 2.0:
        return _mac_cache[1]
    from core import mac_support
    app, title = mac_support.frontmost_window()
    info: dict[str, Any] = {"title": title, "process": app} if (app or title) else {}
    _mac_cache = (now, info)
    return info


def describe_foreground() -> str:
    """A sentence for the system prompt, or "" if nothing is known."""
    win = foreground_window()
    title = (win.get("title") or "")[:120]
    program = win.get("process") or ""
    if not (title or program):
        return ""
    where = f" ({program})" if program else ""
    return f'The user\'s active window: "{title}"{where}.'


def capture_foreground_jpeg() -> bytes | None:
    """A JPEG screenshot of only the front window, or None."""
    box = foreground_window().get("bbox")
    if not box:
        return None
    left, top, right, bottom = box
    if right - left < _MIN_CAPTURE_SIDE or bottom - top < _MIN_CAPTURE_SIDE:
        return None
    try:
        from PIL import ImageGrab
        shot = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
    except Exception:
        return None
    buf = io.BytesIO()
    shot.save(buf, "JPEG", quality=85)
    return buf.getvalue()
