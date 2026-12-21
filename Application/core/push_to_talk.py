"""
core/push_to_talk.py — hold a key to talk to AURON.

With push-to-talk on, the microphone stays closed until the chosen key is held,
and closes again the moment it is released. Handy in calls, noisy rooms, or
whenever AURON should not hear what is said around the PC.

The key is read from one small daemon thread (GetAsyncKeyState on Windows,
CoreGraphics' CGEventSourceKeyState on macOS), so it works while any other
window has focus and needs no extra package. On macOS a key other than Ctrl or
Alt/Option also needs Input Monitoring permission. Other platforms have no
dependency-free global key state, so there the setting is accepted but the
microphone simply stays open as before.

Usage from the voice loop:

    from core import push_to_talk
    push_to_talk.start()                    # once, reads the saved key
    if not push_to_talk.mic_allowed():      # per microphone frame
        return

The Settings panel calls push_to_talk.configure(key) after saving.
"""
from __future__ import annotations

from core import app_paths as _app_paths
import json
import platform
import threading
import time
from pathlib import Path
from typing import Callable

BASE_DIR    = Path(__file__).resolve().parent.parent
CONFIG_PATH = _app_paths.persona_dir() / "persona_config.json"
CONFIG_KEY  = "push_to_talk"

# The keys offered in Settings: value saved -> (label, Windows virtual-key codes).
KEYS: dict[str, tuple[str, tuple[int, ...]]] = {
    "off":        ("Off — always listening", ()),
    "ctrl+space": ("Ctrl + Space",           (0x11, 0x20)),
    "ctrl+alt":   ("Ctrl + Alt",             (0x11, 0x12)),
    "f8":         ("F8",                     (0x77,)),
    "f9":         ("F9",                     (0x78,)),
    "caps_lock":  ("Caps Lock",              (0x14,)),
    "right_ctrl": ("Right Ctrl",             (0xA3,)),
}

_POLL_SECONDS = 1 / 30      # 30 checks a second; costs next to nothing
_SETTLE_SECONDS = 0.06      # a brush of the key shorter than this is ignored


def saved_key() -> str:
    try:
        value = json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get(CONFIG_KEY, "off")
    except Exception:
        value = "off"
    value = str(value or "off").strip().lower()
    return value if value in KEYS else "off"


def label(key: str | None = None) -> str:
    return KEYS.get(key or _state.key, KEYS["off"])[0]


class _HoldToTalk:
    def __init__(self) -> None:
        self.key = "off"
        self.held = False
        self.supported = platform.system() in ("Windows", "Darwin")
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self.listeners: list[Callable[[bool], None]] = []

    @property
    def active(self) -> bool:
        return self.key != "off" and self.supported

    def configure(self, key: str) -> None:
        key = key if key in KEYS else "off"
        with self._lock:
            self.key = key
            self._set_held(False)
            if self.active and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._watch, name="AURON-PushToTalk",
                                                daemon=True)
                self._thread.start()
        self._wake.set()

    def _set_held(self, held: bool) -> None:
        if held == self.held:
            return
        self.held = held
        for listener in list(self.listeners):
            try:
                listener(held)
            except Exception as e:
                print(f"[PushToTalk] listener failed: {e}")

    def _watch(self) -> None:
        try:
            if platform.system() == "Darwin":
                from core import mac_support
                is_down = mac_support.key_state_reader()
                if is_down is None:
                    raise RuntimeError("CoreGraphics is not available")
                read_key = lambda code: 0x8000 if is_down(code) else 0  # noqa: E731
            else:
                import ctypes
                read_key = ctypes.windll.user32.GetAsyncKeyState
        except Exception as e:
            print(f"[PushToTalk] global key watch unavailable: {e}")
            self.supported = False
            return
        pressed_at = 0.0
        while self.active:
            codes = KEYS[self.key][1]
            try:
                down = bool(codes) and all(read_key(code) & 0x8000 for code in codes)
            except Exception:
                down = False
            now = time.monotonic()
            if down:
                pressed_at = pressed_at or now
                if now - pressed_at >= _SETTLE_SECONDS:
                    self._set_held(True)
            else:
                pressed_at = 0.0
                self._set_held(False)
            self._wake.wait(_POLL_SECONDS)
            self._wake.clear()
        self._set_held(False)


_state = _HoldToTalk()


def start() -> str:
    """Apply the saved key. Returns a line for AURON's log."""
    configure(saved_key())
    if _state.key == "off":
        return ""
    if not _state.supported:
        return "SYS: Push-to-talk works on Windows only; the microphone stays open."
    return f"SYS: Push-to-talk on — hold {label()} to talk."


def configure(key: str) -> None:
    _state.configure(str(key or "off").strip().lower())


def on_change(listener: Callable[[bool], None]) -> None:
    """Call listener(held) whenever the key goes down or up."""
    _state.listeners.append(listener)


def is_enabled() -> bool:
    return _state.active


def is_held() -> bool:
    return _state.held


def mic_allowed() -> bool:
    """False while push-to-talk is on and the key is not being held."""
    return not _state.active or _state.held
