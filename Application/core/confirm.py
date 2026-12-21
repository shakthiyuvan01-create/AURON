"""
core/confirm.py: on-screen confirmation for actions AURON must not take alone.

A tool that would post, send, delete or change something calls request()
with a `run` callback. The model gets a "waiting for you" note back at once,
and the HUD shows a Yes/No dialog. Only a click on CONFIRM runs the action;
CANCEL, closing the dialog, or TIMEOUT_SECONDS passing drops it. The model
cannot answer the dialog itself.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

TIMEOUT_SECONDS = 90.0


@dataclass
class _Request:
    key: str
    title: str
    detail: str
    run: Callable[[], str]
    asked_at: float = field(default_factory=time.monotonic)

    def expired(self) -> bool:
        return time.monotonic() - self.asked_at > TIMEOUT_SECONDS


_lock = threading.Lock()
_waiting: Optional[_Request] = None
_show: Callable[[str, str], None] = lambda title, detail: None
_hide: Callable[[], None] = lambda: None
_log_fn: Optional[Callable[[str], None]] = None


def bind(show: Callable[[str, str], None], hide: Callable[[], None],
         log: Optional[Callable[[str], None]] = None) -> None:
    """Connect the HUD: show(title, detail) opens the dialog, log() writes to the activity log."""
    global _show, _hide, _log_fn
    _show, _hide, _log_fn = show, hide, log


def _log(message: str) -> None:
    if _log_fn is not None:
        try:
            _log_fn(message)
            return
        except Exception:
            pass
    print(message)


def pending_title() -> str:
    """Title of the confirmation still on screen, or "" when none is waiting."""
    with _lock:
        if _waiting is None or _waiting.expired():
            return ""
        return _waiting.title


def request(key: str, title: str, detail: str, run: Callable[[], str]) -> str:
    """Ask the user to confirm on screen; `run()` happens only if they click CONFIRM."""
    global _waiting
    with _lock:
        if _waiting is not None and not _waiting.expired():
            return (f"'{_waiting.title}' is still waiting for the user's answer on screen. "
                    "Nothing else was done.")
        _waiting = _Request(key, title, detail, run)
    try:
        _show(title, detail)
    except Exception as exc:
        with _lock:
            _waiting = None
        return f"Could not show the confirmation dialog: {exc}"
    return (f"Waiting for the user to confirm '{title}' on screen. Nothing has happened yet; "
            "tell the user to click CONFIRM or CANCEL.")


def resolve(accepted: bool) -> None:
    """Called by the HUD dialog with the user's answer."""
    global _waiting
    with _lock:
        item, _waiting = _waiting, None
    try:
        _hide()
    except Exception:
        pass
    if item is None:
        return
    if item.expired():
        _log(f"SYS: '{item.title}' timed out; nothing was done.")
        return
    if not accepted:
        _log(f"SYS: Cancelled: {item.title}.")
        return

    def work() -> None:
        try:
            result = item.run()
            _log(f"SYS: {item.title}: {result or 'done.'}")
        except Exception as exc:
            _log(f"SYS: {item.title} failed: {exc}")

    threading.Thread(target=work, daemon=True, name=f"AURON-Confirm-{item.key}").start()
