"""SQLite storage for Neural Memory: memories, their vectors and the links between them.

One file (``core/data/neural_memory.db``) on the user's own disk. Nothing in it
is sent anywhere; the chat model only sees the handful of memories recalled for
the current turn.

Tables
  memories  one row per memory: text, kind, importance, pinned, timestamps
  vectors   one embedding per (memory, engine)
  links     typed edges between memories ("affects", "caused_by", "related", ...)
  meta      small key/value settings (paused, backfill done, ...)
"""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

KINDS = ("fact", "preference", "project", "lesson", "person", "exchange")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT    NOT NULL,
    text          TEXT    NOT NULL,
    source        TEXT    NOT NULL DEFAULT '',
    created       REAL    NOT NULL,
    updated       REAL    NOT NULL,
    last_recalled REAL    NOT NULL DEFAULT 0,
    recall_count  INTEGER NOT NULL DEFAULT 0,
    importance    REAL    NOT NULL DEFAULT 0.5,
    pinned        INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS memories_kind ON memories(kind);
CREATE TABLE IF NOT EXISTS vectors (
    memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    engine    TEXT    NOT NULL,
    vec       BLOB    NOT NULL,
    PRIMARY KEY (memory_id, engine)
);
CREATE TABLE IF NOT EXISTS links (
    src      INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    dst      INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    relation TEXT    NOT NULL,
    weight   REAL    NOT NULL DEFAULT 1.0,
    created  REAL    NOT NULL,
    PRIMARY KEY (src, dst, relation)
);
CREATE INDEX IF NOT EXISTS links_dst ON links(dst);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass
class Memory:
    id: int
    kind: str
    text: str
    source: str = ""
    created: float = 0.0
    updated: float = 0.0
    last_recalled: float = 0.0
    recall_count: int = 0
    importance: float = 0.5
    pinned: bool = False
    links: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "text": self.text, "source": self.source,
            "created": self.created, "updated": self.updated,
            "last_recalled": self.last_recalled, "recall_count": self.recall_count,
            "importance": round(self.importance, 2), "pinned": self.pinned,
            "links": self.links,
        }


def _row_to_memory(row: sqlite3.Row) -> Memory:
    return Memory(
        id=row["id"], kind=row["kind"], text=row["text"], source=row["source"],
        created=row["created"], updated=row["updated"],
        last_recalled=row["last_recalled"], recall_count=row["recall_count"],
        importance=row["importance"], pinned=bool(row["pinned"]),
    )


class MemoryStore:
    """Thread-safe access to the memory database, with an in-RAM vector matrix per engine."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self._matrix: dict[str, tuple[np.ndarray, np.ndarray]] = {}   # engine -> (ids, vectors)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- meta ----------------------------------------------------------------
    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
            self._conn.commit()

    # -- memories ------------------------------------------------------------
    def add(self, kind: str, text: str, vectors: dict[str, np.ndarray], *,
            source: str = "", importance: float = 0.5, pinned: bool = False,
            created: float | None = None) -> int:
        now = time.time()
        created = created or now
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO memories(kind, text, source, created, updated, importance, pinned) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (kind, text, source, created, created, float(importance), int(pinned)))
            memory_id = int(cur.lastrowid)
            for engine, vec in vectors.items():
                self._put_vector(memory_id, engine, vec)
            self._conn.commit()
            self._matrix.clear()
        return memory_id

    def _put_vector(self, memory_id: int, engine: str, vec: np.ndarray) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO vectors(memory_id, engine, vec) VALUES(?, ?, ?)",
            (memory_id, engine, np.asarray(vec, dtype=np.float32).tobytes()))

    def set_vectors(self, items: list[tuple[int, str, np.ndarray]]) -> None:
        with self._lock:
            for memory_id, engine, vec in items:
                self._put_vector(memory_id, engine, vec)
            self._conn.commit()
            self._matrix.clear()

    def get(self, memory_id: int, with_links: bool = False) -> Memory | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
            if not row:
                return None
            memory = _row_to_memory(row)
            if with_links:
                memory.links = self.links_of(memory_id)
        return memory

    def get_many(self, ids: list[int]) -> dict[int, Memory]:
        if not ids:
            return {}
        with self._lock:
            marks = ",".join("?" * len(ids))
            rows = self._conn.execute(f"SELECT * FROM memories WHERE id IN ({marks})", ids).fetchall()
        return {row["id"]: _row_to_memory(row) for row in rows}

    def update(self, memory_id: int, *, text: str | None = None, kind: str | None = None,
               importance: float | None = None, pinned: bool | None = None,
               vectors: dict[str, np.ndarray] | None = None) -> bool:
        # Pinning or re-weighting is not an edit; only new wording or type moves "updated".
        sets, values = (["updated = ?"], [time.time()]) if (text is not None or kind is not None) else ([], [])
        for column, value in (("text", text), ("kind", kind), ("importance", importance)):
            if value is not None:
                sets.append(f"{column} = ?")
                values.append(value)
        if pinned is not None:
            sets.append("pinned = ?")
            values.append(int(pinned))
        if not sets:
            return self.get(memory_id) is not None
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE memories SET {', '.join(sets)} WHERE id = ?", (*values, memory_id))
            if cur.rowcount and vectors is not None:
                self._conn.execute("DELETE FROM vectors WHERE memory_id = ?", (memory_id,))
                for engine, vec in vectors.items():
                    self._put_vector(memory_id, engine, vec)
                self._matrix.clear()
            self._conn.commit()
            return bool(cur.rowcount)

    def mark_recalled(self, ids: list[int]) -> None:
        if not ids:
            return
        now = time.time()
        with self._lock:
            self._conn.executemany(
                "UPDATE memories SET last_recalled = ?, recall_count = recall_count + 1 WHERE id = ?",
                [(now, i) for i in ids])
            self._conn.commit()

    def delete(self, ids: list[int]) -> int:
        """Remove memories for good, with their vectors and links."""
        if not ids:
            return 0
        with self._lock:
            marks = ",".join("?" * len(ids))
            cur = self._conn.execute(f"DELETE FROM memories WHERE id IN ({marks})", ids)
            self._conn.commit()
            self._matrix.clear()
            return cur.rowcount

    def delete_all(self) -> int:
        with self._lock:
            count = self._conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            self._conn.executescript("DELETE FROM links; DELETE FROM vectors; DELETE FROM memories;")
            self._conn.commit()
            self._matrix.clear()
        self.vacuum()
        return count

    def vacuum(self) -> None:
        """Rewrite the file so deleted text does not linger in free pages."""
        with self._lock:
            try:
                self._conn.execute("VACUUM")
            except sqlite3.OperationalError:
                pass

    def list(self, kind: str | None = None, text_filter: str = "", limit: int = 200,
             offset: int = 0) -> list[Memory]:
        where, values = [], []
        if kind:
            where.append("kind = ?")
            values.append(kind)
        if text_filter:
            where.append("text LIKE ?")
            values.append(f"%{text_filter}%")
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM memories {clause} ORDER BY pinned DESC, updated DESC LIMIT ? OFFSET ?",
                (*values, limit, offset)).fetchall()
        return [_row_to_memory(r) for r in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute("SELECT kind, COUNT(*) AS n FROM memories GROUP BY kind").fetchall()
        return {r["kind"]: r["n"] for r in rows}

    def find_text(self, kind: str, text: str) -> Memory | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE kind = ? AND lower(text) = lower(?)", (kind, text)).fetchone()
        return _row_to_memory(row) if row else None

    def missing_vectors(self, engine: str, limit: int = 256) -> list[tuple[int, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT m.id, m.text FROM memories m LEFT JOIN vectors v "
                "ON v.memory_id = m.id AND v.engine = ? WHERE v.memory_id IS NULL LIMIT ?",
                (engine, limit)).fetchall()
        return [(r["id"], r["text"]) for r in rows]

    # -- links ---------------------------------------------------------------
    def link(self, src: int, dst: int, relation: str, weight: float = 1.0) -> bool:
        if src == dst:
            return False
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT OR REPLACE INTO links(src, dst, relation, weight, created) VALUES(?, ?, ?, ?, ?)",
                    (src, dst, relation, float(weight), time.time()))
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:   # one end no longer exists
                return False

    def unlink(self, src: int, dst: int, relation: str | None = None) -> int:
        with self._lock:
            if relation:
                cur = self._conn.execute(
                    "DELETE FROM links WHERE src = ? AND dst = ? AND relation = ?", (src, dst, relation))
            else:
                cur = self._conn.execute(
                    "DELETE FROM links WHERE (src = ? AND dst = ?) OR (src = ? AND dst = ?)",
                    (src, dst, dst, src))
            self._conn.commit()
            return cur.rowcount

    def links_of(self, memory_id: int) -> list[dict]:
        """Links in both directions; ``direction`` says which end ``memory_id`` is."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT l.src, l.dst, l.relation, l.weight, m.text, m.kind FROM links l "
                "JOIN memories m ON m.id = CASE WHEN l.src = ? THEN l.dst ELSE l.src END "
                "WHERE l.src = ? OR l.dst = ? ORDER BY l.weight DESC",
                (memory_id, memory_id, memory_id)).fetchall()
        out, seen = [], {}
        for r in rows:
            outgoing = r["src"] == memory_id
            other = r["dst"] if outgoing else r["src"]
            if other in seen:
                # One line per neighbour: a specific relation beats the automatic "related".
                if out[seen[other]]["relation"] == "related" and r["relation"] != "related":
                    out.pop(seen[other])
                    seen = {o["id"]: i for i, o in enumerate(out)}
                else:
                    continue
            seen[other] = len(out)
            out.append({
                "id": r["dst"] if outgoing else r["src"],
                "relation": r["relation"], "direction": "out" if outgoing else "in",
                "weight": r["weight"], "text": r["text"], "kind": r["kind"],
            })
        return out

    # -- vectors -------------------------------------------------------------
    def matrix(self, engine: str) -> tuple[np.ndarray, np.ndarray]:
        """(ids, vectors) for every memory that has a vector from ``engine``; cached until a write."""
        with self._lock:
            cached = self._matrix.get(engine)
            if cached is not None:
                return cached
            rows = self._conn.execute(
                "SELECT memory_id, vec FROM vectors WHERE engine = ?", (engine,)).fetchall()
            if rows:
                ids = np.fromiter((r["memory_id"] for r in rows), dtype=np.int64, count=len(rows))
                vecs = np.stack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
            else:
                ids, vecs = np.zeros(0, np.int64), np.zeros((0, 1), np.float32)
            self._matrix[engine] = (ids, vecs)
            return ids, vecs
