"""
core/app_paths.py: where AURON keeps the user's data (Microsoft Store edition).

A Store app is installed read-only under C:\\Program Files\\WindowsApps, so
nothing may be written next to the code. Settings, API keys, memory,
databases and logs live in the user's own AppData folder instead:

    Windows   %LOCALAPPDATA%\\AURON
    macOS     ~/Library/Application Support/AURON
    Linux     $XDG_DATA_HOME/AURON  (default ~/.local/share/AURON)

Set AURON_DATA_DIR to use another folder (tests, portable installs).

    data_dir()      the root
    config_dir()    api_keys.json, ui_settings.json, tokens   (was core/config)
    memory_dir()    long-term memory, chat history, notes      (was core/memory)
    persona_dir()   MEMORY.md, USER.md, persona settings       (was core/persona)
    db_dir()        SQLite databases and caches               (was core/data)
    env_file()      .env with provider keys                   (was Application/.env)
    models_dir()    downloaded voice and vision models
    logs_dir()      logs
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "AURON"


def _default_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


def _ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _root() -> Path:
    override = os.environ.get("AURON_DATA_DIR", "").strip()
    return Path(override).expanduser() if override else _default_root()


def data_dir() -> Path:
    return _ensure(_root())


def config_dir() -> Path:
    return _ensure(_root() / "config")


def memory_dir() -> Path:
    return _ensure(_root() / "memory")


def db_dir() -> Path:
    return _ensure(_root() / "data")


def models_dir() -> Path:
    return _ensure(_root() / "models")


def logs_dir() -> Path:
    return _ensure(_root() / "logs")


def persona_dir() -> Path:
    """AURON's editable persona files (MEMORY.md, USER.md, ...), seeded from the
    copies shipped in core/persona the first time they are needed."""
    folder = _ensure(_root() / "persona")
    shipped = app_dir() / "core" / "persona"
    if shipped.is_dir():
        for source in shipped.iterdir():
            target = folder / source.name
            if source.is_file() and not target.exists():
                try:
                    target.write_bytes(source.read_bytes())
                except OSError:
                    pass
    return folder


def env_file() -> Path:
    return data_dir() / ".env"


def api_keys_file() -> Path:
    return config_dir() / "api_keys.json"


def app_dir() -> Path:
    """The read-only folder that holds AURON's code and bundled assets."""
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).parent)
    return Path(__file__).resolve().parent.parent
