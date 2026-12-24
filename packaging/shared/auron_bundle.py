"""What goes into a packaged AURON build — shared by the Windows and macOS specs.

Both PyInstaller specs (packaging/windows/auron.spec, packaging/macos/auron.spec)
import this module, so the list of shipped files, AURON's own modules and the
third-party packages that need their data files lives in one place.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "Application"

# Folders that hold AURON's Python code. Everything under them is imported as a
# hidden import (so PyInstaller finds their dependencies) and copied as data.
CODE_DIRS = ["core", "actions", "agents", "plugins", "smart_home",
             "memory", "dashboard"]
TOP_LEVEL_MODULES = ["smart_home_page", "snake_game"]

# Never ship these (secrets, per-user data, dev-only or unrelated sub-projects).
SKIP_DIRS = {"__pycache__", ".venv", "venv", "node_modules", ".next", "tests",
             "_scratch", "staging", ".git",
             "Data", "reports", "certs"}
SKIP_FILES = {
    ".env", "api_keys.json", "ui_settings.json", "firebase_config.json",
    "smart_home.key", "learned_rules.json", "user_profile.json",
    "user_profile.backup.json", "contacts.json", "MEMORY.md.lock",
    "chat_history.jsonl", "clipboard_history.json", "long_term.json",
    "benchmarks.json", "CLAUDE.md",
}
SKIP_SUFFIXES = (".pyc", ".pyo", ".db", ".sqlite3", ".log", ".lock", ".tmp")
# core/memory keeps personal notes next to code; ship only the code there.
MEMORY_DATA = {("core", "memory", "MEMORY.md"), ("core", "memory", "USER.md")}

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Third-party packages whose data files / binaries PyInstaller misses on its own.
# Names that are not installed on the build machine are skipped (e.g. pycaw on a Mac).
COLLECT_ALL = [
    "kokoro_onnx", "onnxruntime", "kokoro", "misaki", "espeakng_loader", "phonemizer", "en_core_web_sm",
    "spacy", "thinc", "language_tags", "mediapipe", "openwakeword",
    "edge_tts", "miniaudio", "soundfile", "sounddevice", "pycaw", "comtypes",
    "pywinauto", "win10toast", "duckduckgo_search", "kasa", "tinytuya",
    "composio", "google.genai", "googleapiclient", "youtube_transcript_api",
    "qrcode",  # phone-remote QR in Settings > Remote
    "kernels",  # transformers imports it; it reads python_depends.json at import
]

METADATA = [
    "kokoro-onnx", "onnxruntime", "kokoro", "misaki", "spacy", "transformers", "torch", "tqdm", "regex",
    "requests", "packaging", "filelock", "numpy", "tokenizers",
    "huggingface-hub", "safetensors", "pyyaml", "google-genai",
    "google-generativeai", "google-api-python-client", "playwright",
    "composio", "openwakeword", "mediapipe", "edge-tts", "fastapi",
    "uvicorn", "httpx", "pydantic",
]

EXTRA_HIDDEN = [
    "playwright.__main__", "playwright.sync_api", "playwright.async_api",
    "http.server", "uvicorn.logging", "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on", "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore",
    "PyQt6.QtWebChannel", "PyQt6.QtMultimedia",
]
if sys.platform == "win32":
    EXTRA_HIDDEN.append("win32timezone")

EXCLUDES = ["pytest", "IPython", "jupyter", "notebook", "PyQt5", "PySide2", "PySide6"]


def _skip_file(rel: Path) -> bool:
    name = rel.name
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES) or ".bak" in name:
        return True
    return tuple(rel.parts) in MEMORY_DATA


def app_files() -> list[tuple[str, str]]:
    """(source, dest_dir) pairs for every shippable file under Application/."""
    pairs = []
    for top in CODE_DIRS + ["assets", "docs"]:
        base = APP / top
        if not base.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                src = Path(dirpath) / fn
                rel = src.relative_to(APP)
                if _skip_file(rel):
                    continue
                pairs.append((str(src), str(rel.parent)))
    for name in ["requirements.txt", ".env.example", "README.md"] + [m + ".py" for m in TOP_LEVEL_MODULES]:
        if (APP / name).exists():
            pairs.append((str(APP / name), "."))
    for lic in APP.glob("*LICENSE*"):
        pairs.append((str(lic), "."))
    for att in APP.glob("*ATTRIBUTION*.md"):
        pairs.append((str(att), "."))
    # AURON's licence and credits travel with every copy of the app.
    for doc in (APP.parent / "LICENSE", APP.parent / "NOTICE.md", APP / "THIRD-PARTY-CODE.md"):
        if doc.exists():
            pairs.append((str(doc), "."))
    # Optional pre-fetched models (packaging/windows/fetch_models.py).
    models = APP / "models"
    if models.exists():
        for src in models.rglob("*"):
            if src.is_file():
                pairs.append((str(src), str(src.relative_to(APP).parent)))
    return pairs


def app_modules() -> list[str]:
    """Dotted names of every AURON module, found by walking the source tree."""
    mods = list(TOP_LEVEL_MODULES)
    for top in CODE_DIRS:
        base = APP / top
        if not base.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and IDENT.match(d)]
            rel = Path(dirpath).relative_to(APP)
            pkg = ".".join(rel.parts)
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                stem = fn[:-3]
                if not IDENT.match(stem):
                    continue
                mods.append(pkg if stem == "__init__" else f"{pkg}.{stem}")
    return sorted(set(mods))


def third_party() -> tuple[list, list, list]:
    """(datas, binaries, hiddenimports) for the packages listed above."""
    from PyInstaller.utils.hooks import collect_all, copy_metadata

    datas, binaries, hidden = [], [], []
    for pkg in COLLECT_ALL:
        try:
            d, b, h = collect_all(pkg)
        except Exception as exc:  # not installed on this build machine
            print(f"[auron_bundle] skipping {pkg}: {exc}")
            continue
        datas += d
        binaries += b
        hidden += h
    for dist in METADATA:
        try:
            datas += copy_metadata(dist)
        except Exception as exc:
            print(f"[auron_bundle] no metadata for {dist}: {exc}")
    return datas, binaries, hidden


def version_json(build_tmp: Path, version: str, commit: str) -> Path:
    """Write version.json (read by the launcher and the updater) and return it."""
    build_tmp.mkdir(parents=True, exist_ok=True)
    path = build_tmp / "version.json"
    path.write_text(json.dumps({"version": version, "commit": commit}, indent=2), encoding="utf-8")
    return path
