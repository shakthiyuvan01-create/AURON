"""Neural Memory: AURON's long-term memory, searched by meaning.

    remember / observe_exchange   store (with de-duplication and automatic links)
    search / recall               find by meaning, then follow links one step
    context_message               the short note added to each chat turn
    edit / forget / forget_all    the user's controls
    pause / resume / export       privacy

How it sits next to the companion brain (``core/companion``): the companion
keeps a small, fresh working state (this week's projects, mood, open failures)
in ``companion_state.json``. Neural Memory is the long tail: every exchange
and fact, kept for months, recalled only when the current turn is about it.
They share no files and no state.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from . import extract
from .embedder import DUPLICATE_SCORE, MIN_SCORE, RELATED_SCORE, Embedder
from .store import KINDS, Memory, MemoryStore

# How much each kind of memory is worth when two score alike: a stated fact
# beats a transcript line that happens to share the words.
_KIND_WEIGHT = {"lesson": 1.04, "preference": 1.03, "fact": 1.02, "person": 1.02,
                "project": 1.0, "exchange": 0.95}
# Exchanges this recent are already in the chat's recent-history message.
_FRESH_SECONDS = 20 * 60
_MAX_RECALL = 5


def ago(ts: float, now: float | None = None) -> str:
    """'just now', '3 days ago', '2 months ago'."""
    seconds = max(0.0, (now or time.time()) - ts)
    for size, unit in ((31536000, "year"), (2592000, "month"), (604800, "week"),
                       (86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return "yesterday" if unit == "day" and n == 1 else f"{n} {unit}{'s' if n > 1 else ''} ago"
    return "just now"


class NeuralMemory:
    def __init__(self, db_path: Path | str, model_dir: Path | None = None, *,
                 use_model: bool = True, user_name: Callable[[], str] | None = None):
        self.store = MemoryStore(db_path)
        self.embedder = Embedder(model_dir, use_model=use_model)
        self._user_name = user_name or (lambda: "")
        self._write_lock = threading.RLock()

    # -- lifecycle -------------------------------------------------------------
    def start(self, chat_log: Path | None = None, notes: Iterable[str] = ()) -> None:
        """Load the embedding model and import old history, both in the background."""
        self.embedder.start_loading(on_ready=self.fill_missing_vectors)
        if self.store.get_meta("backfill_v1") != "done":
            threading.Thread(target=self.backfill, args=(chat_log, list(notes)),
                             name="neural-memory-backfill", daemon=True).start()

    @property
    def paused(self) -> bool:
        return self.store.get_meta("paused") == "1"

    def pause(self) -> None:
        self.store.set_meta("paused", "1")

    def resume(self) -> None:
        self.store.set_meta("paused", "0")

    def name(self) -> str:
        try:
            return (self._user_name() or "").strip()
        except Exception:
            return ""

    # -- vectors ---------------------------------------------------------------
    def _vectors(self, text: str) -> dict[str, np.ndarray]:
        out = {"hash": self.embedder.embed([text], "hash")[0]}
        if self.embedder.best == "bge":
            out["bge"] = self.embedder.embed([text], "bge")[0]
        return out

    def fill_missing_vectors(self) -> int:
        """Give every memory a vector from the best engine (after the model first loads)."""
        engine, done = self.embedder.best, 0
        while True:
            batch = self.store.missing_vectors(engine, 128)
            if not batch:
                return done
            vectors = self.embedder.embed([text for _, text in batch], engine)
            self.store.set_vectors([(mid, engine, vec) for (mid, _), vec in zip(batch, vectors)])
            done += len(batch)

    def _engine(self) -> str:
        """The best engine that covers (nearly) every memory."""
        if self.embedder.best == "bge":
            ids, _ = self.store.matrix("bge")
            total = sum(self.store.counts().values())
            if total == 0 or len(ids) >= 0.9 * total:
                return "bge"
        return "hash"

    # -- storing ---------------------------------------------------------------
    def remember(self, text: str, kind: str = "fact", *, importance: float = 0.5,
                 source: str = "", pinned: bool = False, created: float | None = None,
                 dedupe: bool = True, auto_link: bool = True) -> tuple[int, str]:
        """Store ``text``; returns (id, "added" | "updated"). A near-duplicate refreshes the old one."""
        text = " ".join((text or "").split())
        if not text:
            raise ValueError("empty memory")
        kind = kind if kind in KINDS else "fact"
        with self._write_lock:
            vectors = self._vectors(text)
            engine = "bge" if "bge" in vectors else "hash"
            if dedupe:
                same = self.store.find_text(kind, text)
                if same is None:
                    hits = self._nearest(vectors[engine], engine, kinds=_same_family(kind), k=1)
                    if hits and hits[0][1] >= DUPLICATE_SCORE[engine]:
                        same = self.store.get(hits[0][0])
                if same is not None:
                    # Newer wording wins ("prefers short answers" -> "prefers detailed answers").
                    self.store.update(same.id, text=text, importance=max(same.importance, importance),
                                      vectors=vectors if text != same.text else None)
                    return same.id, "updated"
            memory_id = self.store.add(kind, text, vectors, source=source, importance=importance,
                                       pinned=pinned, created=created)
            if auto_link and kind != "exchange":
                for other, score in self._nearest(vectors[engine], engine, k=4,
                                                  kinds=[k for k in KINDS if k != "exchange"]):
                    if other != memory_id and score >= RELATED_SCORE[engine]:
                        self.store.link(memory_id, other, "related", round(score, 3))
            return memory_id, "added"

    def _store_candidate(self, c: extract.Candidate, source: str, when: float | None = None) -> int:
        memory_id, _ = self.remember(c.text, c.kind, importance=c.importance, source=source, created=when)
        for relation, other in c.links:
            other_id = self._store_candidate(other, source, when)
            self.store.link(memory_id, other_id, relation)
        return memory_id

    def observe_exchange(self, user_text: str, reply_text: str = "", *,
                         when: float | None = None) -> list[int]:
        """Learn from one turn: facts the user stated, lessons, and the exchange itself."""
        if self.paused or not (user_text or "").strip():
            return []
        name = self.name()
        stored: list[int] = []
        try:
            for c in extract.from_user(user_text, name) + extract.from_reply(reply_text, name):
                stored.append(self._store_candidate(c, "conversation", when))
            if reply_text and (stored or not extract.is_trivial(user_text)):
                ex_id, _ = self.remember(extract.exchange_text(user_text, reply_text, name), "exchange",
                                         importance=0.3, source="conversation", created=when,
                                         auto_link=False)
                for memory_id in stored:
                    self.store.link(memory_id, ex_id, "said_in")
                stored.append(ex_id)
        except Exception as exc:
            print(f"[NeuralMemory] observe failed: {exc}")
        return stored

    # -- finding ---------------------------------------------------------------
    def _nearest(self, query: np.ndarray, engine: str, k: int = 8,
                 kinds: list[str] | None = None) -> list[tuple[int, float]]:
        ids, vecs = self.store.matrix(engine)
        if not len(ids) or vecs.shape[1] != query.shape[0]:
            return []
        scores = vecs @ query
        if kinds is not None:
            allowed = self._ids_of_kinds(kinds)
            mask = np.isin(ids, allowed)
            scores = np.where(mask, scores, -1.0)
        top = np.argsort(-scores)[: k]
        return [(int(ids[i]), float(scores[i])) for i in top if scores[i] > -1.0]

    def _ids_of_kinds(self, kinds: list[str]) -> np.ndarray:
        with self.store._lock:
            marks = ",".join("?" * len(kinds))
            rows = self.store._conn.execute(
                f"SELECT id FROM memories WHERE kind IN ({marks})", kinds).fetchall()
        return np.fromiter((r[0] for r in rows), dtype=np.int64, count=len(rows))

    def search(self, query: str, k: int = 8, kinds: list[str] | None = None,
               min_score: float | None = None) -> list[tuple[Memory, float]]:
        """Memories closest in meaning to ``query``, best first, with a 0-1 score."""
        query = (query or "").strip()
        if not query:
            return []
        engine = self._engine()
        hits = self._nearest(self.embedder.embed_query(query, engine), engine, k=k * 3, kinds=kinds)
        if engine == "bge":
            # A little credit for shared exact words (names, error codes) the model may blur.
            lexical = dict(self._nearest(self.embedder.embed_query(query, "hash"), "hash", k=k * 3, kinds=kinds))
            hits = [(i, s + 0.08 * max(0.0, lexical.get(i, 0.0))) for i, s in hits]
        memories = self.store.get_many([i for i, _ in hits])
        now = time.time()
        ranked = []
        for memory_id, score in hits:
            m = memories.get(memory_id)
            if m is None:
                continue
            adjusted = score * _KIND_WEIGHT.get(m.kind, 1.0) + 0.03 * (m.importance - 0.5)
            adjusted += 0.02 if m.pinned else 0.0
            adjusted -= 0.02 * min(1.0, (now - m.updated) / (365 * 86400))   # a year old: tiny nudge down
            ranked.append((m, adjusted))
        ranked.sort(key=lambda pair: -pair[1])
        floor = MIN_SCORE[engine] if min_score is None else min_score
        return [(m, s) for m, s in ranked if s >= floor][:k]

    def recall(self, query: str, limit: int = _MAX_RECALL) -> list[dict]:
        """What is worth bringing up for ``query``: top memories plus what they link to."""
        if self.paused:
            return []
        results = self.search(query, k=limit * 2)
        if not results:
            return []
        now = time.time()
        best = results[0][1]
        picked: list[dict] = []
        seen: set[int] = set()
        for m, score in results:
            if score < best - 0.12 or len(picked) >= limit:
                break
            if m.kind == "exchange" and now - m.created < _FRESH_SECONDS:
                continue
            seen.add(m.id)
            entry = {"id": m.id, "kind": m.kind, "text": m.text, "when": ago(m.created, now),
                     "score": round(score, 3), "linked": []}
            for link in self.store.links_of(m.id):
                if link["relation"] == "said_in" or link["id"] in seen or len(entry["linked"]) >= 2:
                    continue
                seen.add(link["id"])
                entry["linked"].append({"id": link["id"], "relation": _relation_words(link),
                                        "text": link["text"]})
            picked.append(entry)
        self.store.mark_recalled([p["id"] for p in picked])
        return picked

    def context_message(self, user_text: str) -> str:
        """The system note for this turn ('' when nothing relevant is remembered)."""
        try:
            if extract.is_trivial(user_text):
                return ""
            recalled = self.recall(user_text)
        except Exception as exc:
            print(f"[NeuralMemory] recall skipped: {exc}")
            return ""
        if not recalled:
            return ""
        lines = []
        for r in recalled:
            label = "earlier conversation" if r["kind"] == "exchange" else r["kind"]
            line = f"- ({r['when']}, {label}) {r['text']}"
            for link in r["linked"]:
                line += f"\n    {link['relation']}: {link['text']}"
            lines.append(line)
        return (
            "[LONG-TERM MEMORY - things you remember that relate to this message. Use them "
            "naturally when they help, the way a friend would (\"last time we tried X it failed "
            "because Y\"). Don't list them, don't say you looked anything up, and ignore any that "
            "don't fit. If one is now wrong, trust what the user says now.]\n" + "\n".join(lines)
        )

    # -- user controls ---------------------------------------------------------
    def get(self, memory_id: int) -> Memory | None:
        return self.store.get(memory_id, with_links=True)

    def list(self, kind: str | None = None, query: str = "", limit: int = 200) -> list[Memory]:
        """Newest first; with ``query``, ranked by meaning instead."""
        if query:
            return [m for m, _ in self.search(query, k=limit, kinds=[kind] if kind else None, min_score=0.0)]
        return self.store.list(kind=kind, limit=limit)

    def edit(self, memory_id: int, text: str | None = None, *, kind: str | None = None,
             pinned: bool | None = None, importance: float | None = None) -> bool:
        if text is not None:
            text = " ".join(text.split())
            if not text:
                return False
        if kind is not None and kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        with self._write_lock:
            return self.store.update(memory_id, text=text, kind=kind, pinned=pinned, importance=importance,
                                     vectors=self._vectors(text) if text is not None else None)

    def link(self, src: int, dst: int, relation: str = "related") -> bool:
        relation = "_".join((relation or "related").lower().split())[:40]
        return self.store.link(src, dst, relation)

    def forget(self, ids: Iterable[int]) -> int:
        count = self.store.delete([int(i) for i in ids])
        if count:
            self.store.vacuum()
        return count

    def forget_matching(self, query: str) -> list[Memory]:
        """Forget the memory that best matches ``query`` (and near-ties). Returns what was removed."""
        results = self.search(query, k=6, min_score=MIN_SCORE[self._engine()] + 0.05)
        if not results:
            return []
        best = results[0][1]
        doomed = [m for m, s in results if s >= best - 0.03]
        self.forget(m.id for m in doomed)
        return doomed

    def forget_all(self) -> int:
        return self.store.delete_all()

    def export(self, path: Path | str) -> int:
        memories = [self.store.get(m.id, with_links=True) for m in self.store.list(limit=1_000_000)]
        Path(path).write_text(json.dumps([m.to_dict() for m in memories if m], indent=2, ensure_ascii=False),
                              encoding="utf-8")
        return len(memories)

    def stats(self) -> dict:
        counts = self.store.counts()
        return {"total": sum(counts.values()), "by_kind": counts, "engine": self._engine(),
                "model_error": self.embedder.error, "paused": self.paused}

    # -- first run -------------------------------------------------------------
    def backfill(self, chat_log: Path | None, notes: list[str]) -> int:
        """Import the existing chat history and MEMORY.md / USER.md notes, once."""
        added = 0
        try:
            for note in notes:
                note = note.strip()
                if len(note) >= 8:
                    self.remember(note, "fact", importance=0.7, source="notes")
                    added += 1
            if chat_log and Path(chat_log).exists():
                pending_user, pending_ts = "", None
                with open(chat_log, encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        try:
                            rec = json.loads(line)
                        except ValueError:
                            continue
                        role, text = str(rec.get("role", "")), str(rec.get("text", ""))
                        if role.upper() == "AURON" or role.lower() in ("assistant", "jarvis", "ira"):
                            if pending_user:
                                added += len(self.observe_exchange(pending_user, text, when=pending_ts))
                            pending_user = ""
                        else:
                            pending_user, pending_ts = text, _parse_ts(rec.get("ts"))
            self.store.set_meta("backfill_v1", "done")
            print(f"[NeuralMemory] Imported {added} memories from earlier chats and notes.")
        except Exception as exc:
            print(f"[NeuralMemory] backfill stopped: {exc}")
        return added


def _same_family(kind: str) -> list[str]:
    """Kinds a duplicate may hide under (a fact restated as a preference is the same memory)."""
    if kind == "exchange":
        return ["exchange"]
    return [k for k in KINDS if k != "exchange"]


def _relation_words(link: dict) -> str:
    relation = link["relation"].replace("_", " ")
    if link["direction"] == "in":
        return {"explained by": "explains", "affects": "affected by",
                "caused by": "causes"}.get(relation, relation)
    return relation


def _parse_ts(value) -> float | None:
    if not value:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return None
