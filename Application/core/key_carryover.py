"""
core/key_carryover.py — reuse API keys from an earlier IRA on this computer.

A fresh install from IRA-Setup.exe lands in %LOCALAPPDATA%\\Programs\\IRA with
no .env and no core/config/api_keys.json, so onboarding asked for the Gemini
key again even though the user already had IRA (usually a source copy in
Downloads\\IRA). On the first launch of an install that has no Gemini key,
this module looks for an earlier IRA folder, and copies its keys across:

  * Gemini key (+ backup keys) -> core/config/api_keys.json   (same as Settings)
  * Xkiro and other provider keys -> .env                      (same as onboarding)

It runs once per install (a small marker in core/config remembers the
result, without any key in it). If nothing is found, onboarding asks as
before. Set IRA_IMPORT_KEYS_FROM to a folder to point it at one directly, or
IRA_SKIP_KEY_IMPORT=1 to turn it off.

No Qt and no network, so it is safe to call before anything else starts.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent          # Application/ or install dir
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE = CONFIG_DIR / "api_keys.json"
ENV_FILE = BASE_DIR / ".env"
MARKER = CONFIG_DIR / "key_carryover.json"

# .env keys worth carrying over. Gemini is handled through api_keys.json.
ENV_KEYS = (
    "XKIRO_API_KEY", "XKIRO_MODEL",
    "OPENROUTER_API_KEY", "GROQ_API_KEY", "AIMLAPI_API_KEY", "COMPOSIO_API_KEY",
    "ELEVENLABS_API_KEY",
)
GEMINI_ENV_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

# Folder names that look like an IRA copy (case-insensitive prefix match).
_NAME_PREFIXES = ("ira",)


# ── reading an existing install ───────────────────────────────────────────

def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def parse_env(path: Path) -> Dict[str, str]:
    """KEY=value pairs from a .env file (quotes and `export` stripped)."""
    out: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except Exception:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        elif " #" in v:
            v = v.split(" #", 1)[0].rstrip()
        if k and v:
            out[k] = v
    return out


def read_keys(app_dir: Path) -> Dict[str, object]:
    """Keys found in one IRA folder (Application/ or an install dir)."""
    env = parse_env(app_dir / ".env")
    cfg = _read_json(app_dir / "core" / "config" / "api_keys.json")
    gemini = str(cfg.get("gemini_api_key") or "").strip()
    if not gemini:
        gemini = next((env[n] for n in GEMINI_ENV_NAMES if env.get(n)), "")
    keys: Dict[str, object] = {}
    if gemini:
        keys["gemini"] = gemini
    backups = [str(k).strip() for k in (cfg.get("gemini_backup_keys") or []) if str(k).strip()]
    if backups:
        keys["gemini_backups"] = backups
    for k in ENV_KEYS:
        if env.get(k):
            keys[k] = env[k]
    return keys


def _is_ira_dir(path: Path) -> bool:
    return (path / "core" / "config" / "api_keys.json").is_file() or (
        (path / ".env").is_file() and (path / "core").is_dir())


def _app_dirs_under(folder: Path) -> Iterable[Path]:
    """IRA app folders at or just below *folder*: X, X/Application, X/X/Application."""
    for cand in (folder, folder / "Application"):
        if _is_ira_dir(cand):
            yield cand
    try:
        subs = [p for p in folder.iterdir() if p.is_dir()]
    except OSError:
        return
    for sub in subs:  # e.g. Downloads\Ira-V1.0-main\Ira-V1.0-main\Application
        if sub.name.lower().startswith(_NAME_PREFIXES):
            for cand in (sub, sub / "Application"):
                if _is_ira_dir(cand):
                    yield cand


def search_roots() -> List[Path]:
    """Folders where an earlier IRA usually lives."""
    roots: List[Path] = []
    home = Path(os.path.expanduser("~"))
    for name in ("Downloads", "Desktop", "Documents"):
        roots.append(home / name)
        roots.append(home / "OneDrive" / name)
    roots.append(home)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "Programs")
    return roots


def candidate_dirs(roots: Optional[Iterable[Path]] = None) -> List[Path]:
    """Every IRA folder found, other than this install."""
    seen, out = set(), []
    explicit = os.environ.get("IRA_IMPORT_KEYS_FROM", "").strip()
    folders: List[Path] = []
    if explicit:
        folders.append(Path(explicit))
    for root in (search_roots() if roots is None else roots):
        try:
            children = [p for p in Path(root).iterdir() if p.is_dir()]
        except OSError:
            continue
        folders += [c for c in children if c.name.lower().startswith(_NAME_PREFIXES)]
    here = _resolve(BASE_DIR)
    for folder in folders:
        for app in _app_dirs_under(folder):
            r = _resolve(app)
            if r == here or r in seen:
                continue
            seen.add(r)
            out.append(app)
    return out


def _resolve(p: Path) -> str:
    try:
        return os.path.normcase(str(p.resolve()))
    except OSError:
        return os.path.normcase(str(p))


def _newest_mtime(app_dir: Path) -> float:
    best = 0.0
    for f in (app_dir / ".env", app_dir / "core" / "config" / "api_keys.json"):
        try:
            best = max(best, f.stat().st_mtime)
        except OSError:
            pass
    return best


def find_existing_keys(roots: Optional[Iterable[Path]] = None) -> Tuple[Optional[Path], Dict[str, object]]:
    """(folder, keys) of the most recently updated earlier IRA that has a key."""
    found = []
    for app in candidate_dirs(roots):
        keys = read_keys(app)
        if keys.get("gemini") or any(keys.get(k) for k in ENV_KEYS if k.endswith("_KEY")):
            found.append((bool(keys.get("gemini")), _newest_mtime(app), app, keys))
    if not found:
        return None, {}
    # A copy with a Gemini key wins; among those, the most recently saved one.
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    _, _, app, keys = found[0]
    return app, keys


# ── writing into this install ─────────────────────────────────────────────

def _current_gemini() -> str:
    cfg = _read_json(API_FILE)
    if str(cfg.get("gemini_api_key") or "").strip():
        return str(cfg["gemini_api_key"]).strip()
    env = parse_env(ENV_FILE)
    return next((env[n] for n in GEMINI_ENV_NAMES if env.get(n)), "")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _upsert_env(values: Dict[str, str]) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    out, done = [], set()
    for line in lines:
        s = line.lstrip()
        k = s.split("=", 1)[0].strip() if "=" in s and not s.startswith("#") else ""
        if k in values:
            out.append(f"{k}={values[k]}")
            done.add(k)
        else:
            out.append(line)
    out += [f"{k}={v}" for k, v in values.items() if k not in done]
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


def apply_keys(keys: Dict[str, object]) -> List[str]:
    """Copy *keys* into this install without overwriting anything already set."""
    copied: List[str] = []
    gemini = str(keys.get("gemini") or "")
    if gemini and not _current_gemini():
        cfg = _read_json(API_FILE)
        cfg["gemini_api_key"] = gemini
        if keys.get("gemini_backups") and not cfg.get("gemini_backup_keys"):
            cfg["gemini_backup_keys"] = list(keys["gemini_backups"])  # type: ignore[arg-type]
        _write_json(API_FILE, cfg)
        if not os.environ.get("GEMINI_API_KEY"):
            os.environ["GEMINI_API_KEY"] = gemini
        copied.append("Gemini")
    have = parse_env(ENV_FILE)
    new_env = {k: str(keys[k]) for k in ENV_KEYS if keys.get(k) and not have.get(k)}
    if new_env:
        _upsert_env(new_env)
        for k, v in new_env.items():
            os.environ.setdefault(k, v)
        copied += [k for k in new_env if k.endswith("_KEY")]
    return copied


def _write_marker(info: dict) -> None:
    try:
        _write_json(MARKER, info)
    except Exception:
        pass


def carried_over() -> dict:
    """What the first launch carried over: {"source": path, "keys": [names]} or {}."""
    info = _read_json(MARKER)
    return info if info.get("keys") else {}


def run_once(roots: Optional[Iterable[Path]] = None) -> List[str]:
    """Import keys on the first launch of an install with no Gemini key.

    Returns the names of the keys copied ([] when nothing was done). Never
    raises: a failure here must not stop IRA from starting.
    """
    try:
        if os.environ.get("IRA_SKIP_KEY_IMPORT", "").strip() == "1":
            return []
        if MARKER.exists() or _current_gemini():
            return []
        src, keys = find_existing_keys(roots)
        copied = apply_keys(keys) if keys else []
        _write_marker({"source": str(src) if src and copied else "", "keys": copied})
        if copied:
            print(f"[IRA] Reused {', '.join(copied)} key(s) from your earlier IRA at {src}")
        return copied
    except Exception as e:  # pragma: no cover - defensive
        print(f"[IRA] Could not look for keys from an earlier IRA: {e}")
        return []


if __name__ == "__main__":
    print(run_once() or "nothing copied")
