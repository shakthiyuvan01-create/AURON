"""SQLite persistence and Fernet credential vault for AURON smart home."""
from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet


def _base_dir() -> Path:
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
CONFIG_DIR = BASE_DIR / "core" / "config"
DB_FILE = CONFIG_DIR / "smart_home.sqlite3"
KEY_FILE = CONFIG_DIR / "smart_home.key"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS provider_accounts (
    id TEXT PRIMARY KEY,
    provider_key TEXT NOT NULL,
    account_label TEXT NOT NULL,
    credentials_encrypted TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(provider_key, account_label)
);

CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    provider_account_id TEXT NOT NULL,
    provider_key TEXT NOT NULL,
    external_id TEXT NOT NULL,
    name TEXT NOT NULL,
    manufacturer TEXT NOT NULL,
    room TEXT NOT NULL,
    device_type TEXT NOT NULL,
    image_key TEXT NOT NULL,
    is_on INTEGER NOT NULL DEFAULT 0,
    traits_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(provider_account_id, external_id),
    FOREIGN KEY(provider_account_id) REFERENCES provider_accounts(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_devices_room ON devices(room);

CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at INTEGER NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_activities_created ON activities(created_at DESC);

CREATE TABLE IF NOT EXISTS scenes (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    config_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
"""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _decode_traits(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


class CredentialVault:
    """Encrypts and decrypts JSON credential blobs using a local Fernet key."""

    def __init__(self, key_file: Path = KEY_FILE) -> None:
        self._key_file = Path(key_file)
        self._key_file.parent.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        if self._key_file.exists():
            return self._key_file.read_bytes().strip()
        key = Fernet.generate_key()
        self._key_file.write_bytes(key)
        if os.name == "posix":
            try:
                os.chmod(self._key_file, 0o600)
            except OSError:
                pass
        return key

    def encrypt_json(self, payload: dict[str, Any]) -> str:
        """Serialize and encrypt a JSON dictionary as a UTF-8 token string."""
        raw = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt_json(self, payload: str | None) -> dict[str, Any]:
        """Decrypt a token back into a dict, returning {} on missing/corrupt input."""
        if not payload:
            return {}
        try:
            plaintext = self._fernet.decrypt(payload.encode("utf-8"))
            parsed = json.loads(plaintext.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


class SmartHomeStorage:
    """Thread-safe SQLite store for smart-home accounts, devices, and activity."""

    def __init__(
        self,
        db_path: Path | None = None,
        key_file: Path | None = None,
    ) -> None:
        self._db_path = Path(db_path or DB_FILE)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._vault = CredentialVault(key_file or KEY_FILE)
        self._init_db()

    @contextlib.contextmanager
    def _session(self):
        conn = sqlite3.connect(self._db_path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock, self._session() as conn:
            conn.executescript(_SCHEMA_SQL)

    def _row_to_device(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "provider_account_id": row["provider_account_id"],
            "provider_key": row["provider_key"],
            "account_label": row["account_label"],
            "external_id": row["external_id"],
            "name": row["name"],
            "manufacturer": row["manufacturer"],
            "room": row["room"],
            "device_type": row["device_type"],
            "image_key": row["image_key"],
            "is_on": bool(row["is_on"]),
            "traits": _decode_traits(row["traits_json"]),
            "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
        }

    def save_provider_account(
        self,
        provider_key: str,
        account_label: str,
        credentials: dict[str, Any],
    ) -> str:
        """Insert or update an encrypted provider account and return its ID."""
        stamp = _now_ms()
        encrypted = self._vault.encrypt_json(credentials)
        with self._lock, self._session() as conn:
            existing = conn.execute(
                "SELECT id FROM provider_accounts WHERE provider_key = ? AND account_label = ?",
                (provider_key, account_label),
            ).fetchone()
            if existing:
                account_id = str(existing["id"])
                conn.execute(
                    "UPDATE provider_accounts SET credentials_encrypted = ?, updated_at = ? WHERE id = ?",
                    (encrypted, stamp, account_id),
                )
                return account_id
            account_id = str(uuid.uuid4())
            conn.execute(
                """
                INSERT INTO provider_accounts(
                    id, provider_key, account_label, credentials_encrypted, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (account_id, provider_key, account_label, encrypted, stamp, stamp),
            )
            return account_id

    def get_provider_account(self, account_id: str) -> dict[str, Any] | None:
        """Load and decrypt a provider account by ID."""
        with self._lock, self._session() as conn:
            row = conn.execute(
                "SELECT * FROM provider_accounts WHERE id = ?",
                (account_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "provider_key": row["provider_key"],
            "account_label": row["account_label"],
            "credentials": self._vault.decrypt_json(row["credentials_encrypted"]),
            "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
        }

    def save_devices(
        self,
        provider_account_id: str,
        provider_key: str,
        devices: list[dict[str, Any]],
    ) -> list[str]:
        """Upsert discovered devices for an account and return their IDs."""
        stamp = _now_ms()
        saved_ids: list[str] = []
        with self._lock, self._session() as conn:
            for dev in devices:
                external_id = str(dev["external_id"])
                existing = conn.execute(
                    "SELECT id FROM devices WHERE provider_account_id = ? AND external_id = ?",
                    (provider_account_id, external_id),
                ).fetchone()
                traits_json = json.dumps(dev.get("traits", {}), ensure_ascii=True)
                values = (
                    str(dev["name"]),
                    str(dev.get("manufacturer", "")),
                    str(dev.get("room", "Unassigned")),
                    str(dev.get("device_type", "device")),
                    str(dev.get("image_key", "device")),
                    1 if bool(dev.get("is_on")) else 0,
                    traits_json,
                )
                if existing:
                    device_id = str(existing["id"])
                    conn.execute(
                        """
                        UPDATE devices
                        SET name = ?, manufacturer = ?, room = ?, device_type = ?,
                            image_key = ?, is_on = ?, traits_json = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (*values, stamp, device_id),
                    )
                else:
                    device_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO devices(
                            id, provider_account_id, provider_key, external_id,
                            name, manufacturer, room, device_type, image_key,
                            is_on, traits_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (device_id, provider_account_id, provider_key, external_id, *values, stamp, stamp),
                    )
                saved_ids.append(device_id)
        return saved_ids

    def list_devices(self, search: str = "", room: str = "") -> list[dict[str, Any]]:
        """List stored devices optionally filtered by search text and room."""
        clauses: list[str] = []
        params: list[Any] = []
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(d.name LIKE ? OR d.manufacturer LIKE ? OR d.room LIKE ?)")
            params.extend((like, like, like))
        if room:
            clauses.append("d.room = ?")
            params.append(room)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT d.*, p.account_label
            FROM devices d
            JOIN provider_accounts p ON p.id = d.provider_account_id
            {where_sql}
            ORDER BY d.updated_at DESC, d.created_at DESC
        """
        with self._lock, self._session() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_device(row) for row in rows]

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        """Fetch a single device by primary key."""
        with self._lock, self._session() as conn:
            row = conn.execute(
                """
                SELECT d.*, p.account_label
                FROM devices d
                JOIN provider_accounts p ON p.id = d.provider_account_id
                WHERE d.id = ?
                """,
                (device_id,),
            ).fetchone()
        return self._row_to_device(row) if row is not None else None

    def update_device(
        self,
        device_id: str,
        *,
        name: str | None = None,
        room: str | None = None,
        is_on: bool | None = None,
        traits: dict[str, Any] | None = None,
    ) -> None:
        """Update mutable fields of a device, merging any provided traits."""
        current = self.get_device(device_id)
        if current is None:
            return
        merged_traits = dict(current.get("traits") or {})
        if traits:
            merged_traits.update(traits)
        next_name = name if name else current["name"]
        next_room = room if room else current["room"]
        next_on = current["is_on"] if is_on is None else bool(is_on)
        with self._lock, self._session() as conn:
            conn.execute(
                """
                UPDATE devices
                SET name = ?, room = ?, is_on = ?, traits_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    next_name,
                    next_room,
                    1 if next_on else 0,
                    json.dumps(merged_traits, ensure_ascii=True),
                    _now_ms(),
                    device_id,
                ),
            )

    def forget_device(self, device_id: str) -> None:
        """Remove a device record by ID."""
        with self._lock, self._session() as conn:
            conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))

    def log_activity(self, title: str, detail: str) -> None:
        """Append an activity log entry."""
        with self._lock, self._session() as conn:
            conn.execute(
                "INSERT INTO activities(created_at, title, detail) VALUES (?, ?, ?)",
                (_now_ms(), title, detail),
            )

    def recent_activity(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return the most recent activity entries, newest first."""
        cap = max(1, int(limit))
        with self._lock, self._session() as conn:
            rows = conn.execute(
                "SELECT created_at, title, detail FROM activities ORDER BY created_at DESC LIMIT ?",
                (cap,),
            ).fetchall()
        return [
            {
                "created_at": int(row["created_at"]),
                "title": row["title"],
                "detail": row["detail"],
            }
            for row in rows
        ]

    def count_devices(self) -> int:
        """Return the total number of stored devices."""
        with self._lock, self._session() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM devices").fetchone()
        return int(row["c"]) if row is not None else 0
