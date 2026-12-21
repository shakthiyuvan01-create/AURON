"""Neural Memory 2.0: long-term, meaning-searchable memory that stays on this computer.

    from core.neural_memory import get_memory
    mem = get_memory()
    mem.observe_exchange(user_text, reply_text)   # after each reply
    note = mem.context_message(user_text)         # before each reply

Data: ``core/data/neural_memory.db`` (SQLite). Embedding model:
``core/data/models`` (downloaded once, then offline). Both are git-ignored.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from .engine import NeuralMemory, ago
from .store import KINDS, Memory

__all__ = ["NeuralMemory", "Memory", "KINDS", "ago", "get_memory", "data_dir", "start"]

_instance: NeuralMemory | None = None
_lock = threading.Lock()


def data_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    else:
        base = Path(__file__).resolve().parents[2]
    return base / "core" / "data"


def _user_name() -> str:
    try:
        from core.user_profile import address_name
        name = address_name()
    except Exception:
        return ""
    return "" if name.lower() == "friend" else name


def get_memory() -> NeuralMemory:
    """The shared memory for this AURON process."""
    global _instance
    with _lock:
        if _instance is None:
            folder = data_dir()
            _instance = NeuralMemory(folder / "neural_memory.db", folder / "models",
                                     use_model=os.environ.get("AURON_MEMORY_MODEL", "1") != "0",
                                     user_name=_user_name)
        return _instance


def start() -> NeuralMemory:
    """Open the memory, load the embedding model and import old chats (background)."""
    memory = get_memory()
    chat_log, notes = None, []
    try:
        from core.memory.memory_manager import CHAT_LOG_PATH
        chat_log = CHAT_LOG_PATH
    except Exception:
        pass
    try:
        from core.memory.memory_tool import get_memory_store
        store = get_memory_store()
        notes = list(store.user_entries) + list(store.memory_entries)
    except Exception:
        pass
    memory.start(chat_log, notes)
    return memory
