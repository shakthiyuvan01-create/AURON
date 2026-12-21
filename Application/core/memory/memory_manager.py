"""
core/memory/memory_manager.py: AURON's simple long-term facts and chat log.

    long_term.json      {"identity": {"name": {"value": "..."}}, "preferences": {...}, ...}
    chat_history.jsonl  one {"ts", "role", "text"} line per message

Both live in the user's AppData (core.app_paths.memory_dir()). The richer
MEMORY.md / USER.md store is core/memory/memory_engine.py; this module keeps
the older key-value facts and the running chat log it reads from.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from core.app_paths import memory_dir

CATEGORIES = ("identity", "preferences", "projects", "relationships", "wishes", "notes")
VALUE_LIMIT = 380            # characters kept per fact
PROMPT_LIMIT = 2200          # characters of facts put in the system prompt

_lock = threading.RLock()


def memory_path() -> Path:
    return memory_dir() / "long_term.json"


def chat_log_path() -> Path:
    return memory_dir() / "chat_history.jsonl"


# Older callers read these names.
MEMORY_PATH = memory_path()
CHAT_LOG_PATH = chat_log_path()
CHAT_HISTORY_DIR = memory_dir()


# ── facts ────────────────────────────────────────────────────────────────────

def _blank() -> dict:
    return {category: {} for category in CATEGORIES}


def load_memory() -> dict:
    with _lock:
        try:
            data = json.loads(memory_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _blank()
    memory = _blank()
    if isinstance(data, dict):
        for category, facts in data.items():
            if isinstance(facts, dict):
                memory[category] = facts
    return memory


def save_memory(memory: dict) -> None:
    path = memory_path()
    tmp = path.with_suffix(".tmp")
    with _lock:
        tmp.write_text(json.dumps(memory, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)


def _clip(value) -> str:
    text = str(value).strip()
    return text if len(text) <= VALUE_LIMIT else text[:VALUE_LIMIT - 1] + "…"


def _merge(into: dict, update: dict) -> bool:
    """Merge nested facts; plain values become {"value": ...}. True if anything changed."""
    changed = False
    for key, value in update.items():
        if isinstance(value, dict) and "value" not in value:
            branch = into.setdefault(key, {})
            if isinstance(branch, dict):
                changed |= _merge(branch, value)
            continue
        new = {"value": _clip(value["value"] if isinstance(value, dict) else value),
               "updated": datetime.now().date().isoformat()}
        old = into.get(key)
        if not isinstance(old, dict) or old.get("value") != new["value"]:
            into[key] = new
            changed = True
    return changed


def update_memory(memory_update: dict) -> dict:
    """Merge `memory_update` ({"category": {"key": value}}) into long-term memory."""
    with _lock:
        memory = load_memory()
        if isinstance(memory_update, dict) and _merge(memory, memory_update):
            save_memory(memory)
        return memory


def remember(key: str, value: str, category: str = "notes") -> str:
    update_memory({category: {key: value}})
    return f"Remembered {key}."


def forget(key: str, category: str = "notes") -> str:
    with _lock:
        memory = load_memory()
        if memory.get(category, {}).pop(key, None) is None:
            return f"I had nothing saved as {key}."
        save_memory(memory)
    return f"Forgot {key}."


def format_memory_for_prompt(memory: dict | None) -> str:
    """Facts as short lines for the system prompt, identity first."""
    if not memory:
        return ""
    lines: list[str] = []
    for category in CATEGORIES + tuple(k for k in memory if k not in CATEGORIES):
        facts = memory.get(category) or {}
        for key, entry in facts.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            if value not in (None, ""):
                lines.append(f"{category}/{key}: {value}")
    text = "\n".join(lines)
    if len(text) > PROMPT_LIMIT:
        text = text[:PROMPT_LIMIT].rsplit("\n", 1)[0]
    return f"[WHAT YOU KNOW ABOUT THE USER]\n{text}" if text else ""


# ── chat log ─────────────────────────────────────────────────────────────────

def append_chat(role: str, text: str) -> None:
    """Add one message to the private on-disk chat history."""
    text = (text or "").strip()
    if not text:
        return
    line = json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                       "role": role, "text": text}, ensure_ascii=False)
    try:
        with _lock, chat_log_path().open("a", encoding="utf-8") as log:
            log.write(line + "\n")
    except OSError as exc:
        print(f"[Memory] chat log not written: {exc}")


def _tail_lines(path: Path, count: int, block: int = 65536) -> list[str]:
    """Last `count` lines without reading a large log in full."""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        data = b""
        while size > 0 and data.count(b"\n") <= count:
            step = min(block, size)
            size -= step
            handle.seek(size)
            data = handle.read(step) + data
    return data.decode("utf-8", errors="replace").splitlines()[-count:]


def recent_chat_context(max_msgs: int = 30, max_chars: int = 1400) -> str:
    """The end of the chat history, ready for the system prompt."""
    path = chat_log_path()
    if not path.exists():
        return ""
    try:
        with _lock:
            raw = _tail_lines(path, max_msgs)
    except OSError:
        return ""
    messages = []
    for line in raw:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        messages.append(f"{item.get('role', '?')}: {item.get('text', '')}")
    if not messages:
        return ""
    body = "\n".join(messages)
    if len(body) > max_chars:
        body = "…" + body[-max_chars:]
    return ("[RECENT CONVERSATION — earlier chats with the user; use them naturally, "
            "do not read them back]\n" + body + "\n")
