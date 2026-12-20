"""Quick notes: "remember this ..." and "what did I ask you to remember?".

  * "Auron, remember this: the spare key is under the blue pot"  -> saved with a timestamp
  * "remember this" (nothing after it)                          -> the next sentence is the note
  * "what did I ask you to remember?"                            -> the most recent notes
  * "what's my note about the spare key?"                        -> the notes that match
  * "forget my note about the spare key" / "delete my last note" -> removed

Notes live in AURON's per-user data folder (%LOCALAPPDATA%\\AURON\\notes\\notes.json,
~/Library/Application Support/AURON/notes/notes.json on macOS), so they survive restarts
and updates. Settings > Notes lists them for review and deletion.

Pure Python, no Qt, so the store and the phrase matching are unit-tested on their own.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

MAX_NOTE_CHARS = 2000
RECENT_COUNT = 5            # notes read out for "what did I ask you to remember?"
PENDING_SECONDS = 30.0      # after a bare "remember this", how long the next sentence counts

_lock = threading.RLock()
_path_override: Path | None = None   # tests point the store at a temp folder
_pending_until = 0.0


# ── storage ───────────────────────────────────────────────────────────────
def notes_path() -> Path:
    if _path_override is not None:
        return _path_override
    from core.user_paths import get_user_data_dir
    folder = get_user_data_dir() / "notes"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "notes.json"


def set_path(path: Path | str | None) -> None:
    """Use another notes file (tests). None restores the default."""
    global _path_override
    _path_override = Path(path) if path else None


def _read() -> list[dict]:
    try:
        data = json.loads(notes_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except Exception as error:
        print(f"[Notes] could not read notes: {error}")
        return []
    notes = data.get("notes", []) if isinstance(data, dict) else data
    return [n for n in notes if isinstance(n, dict) and n.get("id") and n.get("text")]


def _write(notes: list[dict]) -> None:
    """Atomic write: a crash mid-save never leaves a half-written file."""
    path = notes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".notes-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "notes": notes}, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def all_notes() -> list[dict]:
    """Every note, newest first."""
    with _lock:
        return list(reversed(_read()))   # stored oldest first, in the order they were said


def add(text: str, source: str = "voice") -> dict | None:
    text = re.sub(r"\s+", " ", str(text or "")).strip().strip("\"'").strip()
    if not text:
        return None
    text = text[:MAX_NOTE_CHARS]
    text = text[0].upper() + text[1:]
    note = {
        "id": uuid.uuid4().hex[:12],
        "text": text,
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": source,
    }
    with _lock:
        notes = _read()
        notes.append(note)
        _write(notes)
    return note


def delete(note_id: str) -> bool:
    with _lock:
        notes = _read()
        kept = [n for n in notes if n.get("id") != note_id]
        if len(kept) == len(notes):
            return False
        _write(kept)
        return True


def clear() -> int:
    with _lock:
        count = len(_read())
        _write([])
        return count


# ── search ────────────────────────────────────────────────────────────────
_STOP = set("""a an the and or but of to in on at for with about from by is are was were be been it its
this that these those my me i you your our we he she they them his her their what whats which who when where
how did do does done have has had any some note notes remember remembered ask asked tell told said say""".split())
_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(str(text or "").lower()):
        if w in _STOP or len(w) < 2:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def search(query: str, limit: int = 5) -> list[dict]:
    """Notes that match `query`, best first (ties: newest first)."""
    q = str(query or "").strip().lower()
    wanted = _words(q)
    scored = []
    for index, note in enumerate(all_notes()):
        body = note["text"].lower()
        have = _words(body)
        score = len(wanted & have) * 2
        # partial words: "pass" finds "password", "keys" finds "key"
        score += sum(1 for w in wanted - have if any(h.startswith(w) or w.startswith(h) for h in have if len(h) > 2))
        if q and len(q) > 3 and q in body:
            score += 3
        if score:
            scored.append((score, -index, note))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [note for _score, _order, note in scored[:limit]]


# ── speaking ──────────────────────────────────────────────────────────────
def when(note: dict, now: datetime | None = None) -> str:
    """'today at 3:07 PM', 'yesterday at 9:15 AM', 'on 4 Dec at 8:00 PM'."""
    try:
        made = datetime.fromisoformat(note["created"])
    except Exception:
        return ""
    now = now or datetime.now(made.tzinfo)
    clock = made.strftime("%I:%M %p").lstrip("0")
    days = (now.date() - made.date()).days
    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"yesterday at {clock}"
    day = made.strftime("%d %b").lstrip("0")
    if made.year != now.year:
        day += f" {made.year}"
    return f"on {day} at {clock}"


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text[-1:] in ".!?" else text + "."


def _read_out(notes: list[dict]) -> str:
    parts = []
    for i, note in enumerate(notes):
        lead = "First" if i == 0 and len(notes) > 1 else ("And" if i == len(notes) - 1 and len(notes) > 1 else "")
        stamp = when(note)
        line = f"{stamp[0].upper() + stamp[1:]}: {_sentence(note['text'])}" if stamp else _sentence(note["text"])
        parts.append(f"{lead}, {line[0].lower() + line[1:]}" if lead else line)
    return " ".join(parts)


# ── phrase matching ───────────────────────────────────────────────────────
_LEAD = re.compile(r"^(?:(?:hey|hi|ok|okay)\s+)?(?:auron|aaron|aron|arun|iris|ira)\s*[,:;]?\s+", re.IGNORECASE)
_POLITE = re.compile(r"^(?:(?:please|can you|could you|would you|will you)\s+)+", re.IGNORECASE)

SAVE_RE = re.compile(
    r"^(?:(?:please\s+)?remember\s+(?:this|that|the\s+following)(?:\s+(?:note|for\s+me))?"
    r"|(?:(?:make|take|save|add|write(?:\s+down)?|jot(?:\s+down)?)\s+(?:a|this|the|that)\s+note(?:\s+(?:that|saying|of))?)"
    r"|note\s+(?:this|that)(?:\s+down)?"
    r"|don'?t\s+(?:let\s+me\s+)?forget(?:\s+(?:this|that))?)"
    r"(?:\s*[,:;.\-]\s*|\s+|$)(?P<text>.*)$",
    re.IGNORECASE,
)
RECALL_ALL_RE = re.compile(
    r"^(?:what\s+(?:did|have)\s+i\s+(?:ask(?:ed)?|tell|told)\s+you\s+to\s+remember"
    r"|what\s+(?:are|were)\s+my\s+(?:notes|reminder\s+notes)"
    r"|what\s+notes\s+do\s+(?:i|you)\s+have"
    r"|(?:read|show|list|tell)\s+(?:me\s+)?(?:all\s+)?(?:of\s+)?my\s+notes"
    r"|(?:my|any)\s+notes)$",
    re.IGNORECASE,
)
RECALL_TOPIC_RE = re.compile(
    r"^(?:what\s+(?:did|have)\s+i\s+(?:ask(?:ed)?|tell|told)\s+you\s+to\s+remember\s+(?:about|regarding|on)"
    r"|what(?:'s|\s+is|\s+was|\s+are|\s+were)\s+(?:my|the)\s+notes?\s+(?:about|on|regarding|for)"
    r"|(?:do\s+i\s+have|is\s+there)\s+(?:a|any)\s+notes?\s+(?:about|on|regarding|for)"
    r"|(?:find|read|show|get)\s+(?:me\s+)?(?:my|the)\s+notes?\s+(?:about|on|regarding|for))"
    r"\s+(?P<topic>.+)$",
    re.IGNORECASE,
)
DELETE_LAST_RE = re.compile(
    r"^(?:delete|remove|forget|erase|scratch)\s+(?:my|the|that)\s+(?:last|latest|newest|most\s+recent)\s+note"
    r"|^(?:delete|remove|forget|erase|scratch)\s+that\s+note$",
    re.IGNORECASE,
)
DELETE_TOPIC_RE = re.compile(
    r"^(?:delete|remove|forget|erase)\s+(?:my|the)\s+notes?\s+(?:about|on|regarding|for)\s+(?P<topic>.+)$",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = _LEAD.sub("", text, count=1)
    text = _POLITE.sub("", text)
    return text.strip()


def _bare(text: str) -> str:
    return re.sub(r"\s+(?:please|now|for me)$", "", text.rstrip(" .!?"), flags=re.IGNORECASE).strip()


def _topic(text: str) -> str:
    return re.sub(r"^(?:the|my|a)\s+", "", text.strip(" .!?\"'"), flags=re.IGNORECASE)


def set_pending(seconds: float = PENDING_SECONDS) -> None:
    global _pending_until
    _pending_until = time.monotonic() + seconds


def take_pending() -> bool:
    global _pending_until
    waiting = time.monotonic() < _pending_until
    _pending_until = 0.0
    return waiting


def match(text: str, pending: bool = False) -> dict | None:
    """quick_notes parameters for a notes command, or None.

    `pending` is True right after a bare "remember this": the whole sentence is the note.
    """
    t = _clean(text)
    if not t:
        return None
    bare = _bare(t)
    if pending:
        if re.fullmatch(r"(?:never\s*mind|cancel|forget\s+it|nothing|stop)", bare, re.IGNORECASE):
            return {"action": "cancel"}
        return {"action": "save", "text": t}
    m = SAVE_RE.match(t)
    if m:
        body = m.group("text").strip(" .,:;-")
        # "remember this note" / "remember that" alone: ask for the note.
        if not body or re.fullmatch(r"(?:note|one|please|for\s+me|down)", body, re.IGNORECASE):
            return {"action": "await"}
        return {"action": "save", "text": body}
    m = RECALL_TOPIC_RE.match(bare)
    if m:
        return {"action": "recall", "query": _topic(m.group("topic"))}
    if RECALL_ALL_RE.match(bare):
        return {"action": "recall"}
    if DELETE_LAST_RE.match(bare):
        return {"action": "delete_last"}
    m = DELETE_TOPIC_RE.match(bare)
    if m:
        return {"action": "delete", "query": _topic(m.group("topic"))}
    return None


# ── actions ───────────────────────────────────────────────────────────────
def handle(params: dict | None) -> str:
    """Run a quick_notes command and return what AURON says."""
    params = dict(params or {})
    action = str(params.get("action") or "").lower()
    query = str(params.get("query") or "").strip()

    if action == "await":
        set_pending()
        return "Sure. What should I remember?"
    if action == "cancel":
        return "Okay, I won't save anything."
    if action == "save":
        note = add(params.get("text", ""), source=str(params.get("source") or "voice"))
        if not note:
            set_pending()
            return "I didn't catch the note. What should I remember?"
        return f"Got it. I'll remember that: {_sentence(note['text'])}"

    if action in ("recall", "list", "search"):
        notes = all_notes()
        if not notes:
            return "You haven't asked me to remember anything yet."
        if query:
            found = search(query)
            if not found:
                return f"I don't have a note about {query}."
            if len(found) == 1:
                stamp = when(found[0])
                return f"You told me{' ' + stamp if stamp else ''}: {_sentence(found[0]['text'])}"
            return f"I found {len(found)} notes about {query}. " + _read_out(found)
        recent = notes[:RECENT_COUNT]
        if len(notes) == 1:
            return f"You asked me to remember one thing, {when(notes[0])}: {_sentence(notes[0]['text'])}"
        intro = f"You have {len(notes)} notes."
        if len(notes) > RECENT_COUNT:
            intro += f" Here are the latest {RECENT_COUNT}; the rest are in Settings, Notes."
        return f"{intro} {_read_out(recent)}"

    if action == "delete_last":
        notes = all_notes()
        if not notes:
            return "There are no notes to delete."
        delete(notes[0]["id"])
        return f"Deleted your last note: {_sentence(notes[0]['text'])}"
    if action == "delete":
        if params.get("id"):
            return "Note deleted." if delete(str(params["id"])) else "I couldn't find that note."
        found = search(query, limit=1) if query else []
        if not found:
            return f"I don't have a note about {query}." if query else "Which note should I delete?"
        delete(found[0]["id"])
        return f"Deleted the note: {_sentence(found[0]['text'])}"

    return "I can save a note, read your notes back, or delete one."
