"""Saved 3D Studio scenes: JSON files in %LOCALAPPDATA%\\AURON\\3D Studio\\Scenes\\
(sample scenes ship in Application/assets/studio_scenes/ and are copied there once).

A scene file lists every object (type, position, rotation, scale, colour) and
carries the files of any imported 3D models, so it opens the same on any PC.
Used by the Save/Open buttons in the studio and by the design_3d voice tool.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from core.app_paths import data_dir

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "assets" / "studio_scenes"
SCENES_DIR = data_dir() / "3D Studio" / "Scenes"


def _seed_samples() -> None:
    if SCENES_DIR.exists() or not SAMPLES_DIR.is_dir():
        return
    SCENES_DIR.mkdir(parents=True, exist_ok=True)
    for sample in SAMPLES_DIR.glob("*.json"):
        (SCENES_DIR / sample.name).write_bytes(sample.read_bytes())


def safe_name(name: str) -> str:
    stem = re.sub(r"\.json$", "", str(name or "").strip(), flags=re.IGNORECASE)
    stem = re.sub(r"[^A-Za-z0-9 _-]+", "", stem).strip()
    return stem[:80] or time.strftime("scene_%Y%m%d_%H%M%S")


def scene_path(name: str) -> Path:
    raw = str(name or "").strip().strip('"')
    if re.match(r"^[A-Za-z]:[\\/]", raw) or raw.startswith("/"):
        path = Path(raw)
        return path if path.suffix.lower() == ".json" else path.with_suffix(".json")
    return SCENES_DIR / f"{safe_name(raw)}.json"


def save_scene(name: str, data: str) -> Path:
    json.loads(data)                      # refuse to write something that isn't a scene
    path = scene_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(path)
    return path


def list_scenes() -> list[str]:
    if SCENES_DIR == data_dir() / "3D Studio" / "Scenes":
        _seed_samples()
    if not SCENES_DIR.is_dir():
        return []
    files = sorted(SCENES_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.stem for p in files]


def load_scene(name: str) -> str | None:
    path = scene_path(name)
    return path.read_text(encoding="utf-8") if path.is_file() else None
