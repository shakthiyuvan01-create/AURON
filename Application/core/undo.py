"""Undo for things AURON changes: files moved or written, settings adjusted.

An action that changes something records how to put it back:

    before = get_volume()
    set_volume(30)
    push_undo("set the volume to 30%", lambda: set_volume(before) or "Volume restored.")

``undo_last()`` runs the most recent one. Only the last few changes are kept,
because a reverse step may hold old file contents in memory and nobody asks
to undo something from an hour ago.
"""
from __future__ import annotations

import threading
from collections import deque
from typing import Callable, NamedTuple

MAX_DEPTH = 10


class Change(NamedTuple):
    label: str
    reverse: Callable[[], str | None]


_changes: deque[Change] = deque(maxlen=MAX_DEPTH)
_lock = threading.Lock()


def push_undo(label: str, reverse: Callable[[], str | None]) -> None:
    """Remember that `label` happened and how to reverse it. Never raises."""
    if callable(reverse):
        with _lock:
            _changes.append(Change(str(label)[:120], reverse))


def can_undo() -> bool:
    with _lock:
        return bool(_changes)


def peek() -> str:
    with _lock:
        return _changes[-1].label if _changes else ""


def history() -> list[str]:
    """Labels, newest first."""
    with _lock:
        return [c.label for c in reversed(_changes)]


def undo_last() -> str:
    # Taken off the list before running, so a reverse step that fails is not
    # retried against files that have changed since.
    with _lock:
        change = _changes.pop() if _changes else None
    if change is None:
        return "There's nothing for me to undo. I can only undo changes I made myself."
    try:
        note = change.reverse() or ""
    except Exception as e:
        return f"I couldn't undo \"{change.label}\": {e}"
    return f"Undone: {change.label}." + (f" {note}" if note else "")


def clear() -> None:
    with _lock:
        _changes.clear()
