"""Files and folders: list, create, read, write, move, copy, rename, delete,
search, largest files, disk usage, file info and desktop tidy-up.

Everything stays inside the user's home folder. Each change is recorded with
``core.undo`` so "undo that" reverses it, and deletes go to the Recycle Bin.

Folder names such as "desktop" or "documents" are looked up with Windows'
own known-folder API, so a Desktop that OneDrive has moved is still found.
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from core.undo import push_undo

_UNDO_TEXT_LIMIT = 1_000_000          # bytes of old contents kept to undo a write
_SCAN_LIMIT = 20_000                  # entries looked at by find / largest
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "AppData", "$Recycle.Bin"}

# Windows known-folder ids (KNOWNFOLDERID).
_KNOWN_FOLDERS = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}

_FILE_GROUPS = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".md", ".xls", ".xlsx", ".csv",
                  ".ppt", ".pptx", ".odt", ".ods", ".odp"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v", ".flv"},
    "Music": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".xml", ".c", ".cpp", ".java",
             ".cs", ".go", ".rs", ".sh", ".ps1"},
    "Installers": {".exe", ".msi"},
}
# Shortcuts are how people launch things from the desktop; tidying never moves them.
_LEAVE_ON_DESKTOP = {".lnk", ".url", ".ini"}


class FileError(Exception):
    pass


# ── Locations ────────────────────────────────────────────────────────────────

def _known_folder(key: str) -> Path | None:
    if sys.platform != "win32" or key not in _KNOWN_FOLDERS:
        return None
    import ctypes
    from ctypes import wintypes
    import uuid

    guid = uuid.UUID(_KNOWN_FOLDERS[key])

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    g = GUID(guid.fields[0], guid.fields[1], guid.fields[2],
             (ctypes.c_ubyte * 8).from_buffer_copy(guid.bytes[8:]))
    out = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
            return None
        return Path(out.value)
    except Exception:
        return None
    finally:
        if out:
            ctypes.windll.ole32.CoTaskMemFree(out)


def folder(key: str) -> Path:
    """Path of a named user folder (desktop, documents, downloads, ...)."""
    key = key.strip().lower()
    if key in ("home", "~", "user"):
        return Path.home()
    return _known_folder(key) or Path.home() / key.capitalize()


def resolve(path: str = "", name: str = "") -> Path:
    """Turn the tool's path/name pair into an absolute path inside home."""
    raw = (path or "desktop").strip().strip('"')
    lowered = raw.lower()
    if lowered in _KNOWN_FOLDERS or lowered in ("home", "~", "user"):
        base = folder(lowered)
    else:
        first, _, rest = raw.replace("\\", "/").partition("/")
        if first.lower() in _KNOWN_FOLDERS:          # "desktop/notes" style
            base = folder(first) / rest
        else:
            base = Path(os.path.expandvars(raw)).expanduser()
            if not base.is_absolute():
                base = folder("desktop") / base
    target = (base / name) if name else base
    return _inside_home(target)


def _inside_home(target: Path) -> Path:
    full = target.resolve()
    home = Path.home().resolve()
    roots = {home} | {p.resolve() for p in map(_known_folder, _KNOWN_FOLDERS) if p}
    if not any(full == r or full.is_relative_to(r) for r in roots):
        raise FileError(f"I only work with files in your user folders, not {full}.")
    return full


def _protected(target: Path) -> bool:
    keep = {Path.home().resolve()} | {folder(k).resolve() for k in _KNOWN_FOLDERS}
    return target.resolve() in keep


def _size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _walk(root: Path):
    """Files under root, skipping tool and system folders, up to _SCAN_LIMIT entries."""
    seen = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            seen += 1
            if seen > _SCAN_LIMIT:
                return
            yield Path(dirpath) / f


# ── Undo helpers ─────────────────────────────────────────────────────────────

def _undo_put_back(original: Path, now_at: Path):
    def run() -> str:
        if not now_at.exists():
            return f"{now_at.name} isn't there any more, so nothing was moved back."
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(now_at), str(original))
        return f"{original.name} is back in {original.parent.name}."
    return run


def _undo_remove(created: Path):
    def run() -> str:
        if not created.exists():
            return f"{created.name} is already gone."
        if created.is_dir():
            if any(created.iterdir()):
                return f"{created.name} has files in it now, so I left it alone."
            created.rmdir()
        else:
            created.unlink()
        return f"Removed {created.name}."
    return run


def _undo_contents(target: Path, before: str | None):
    def run() -> str:
        if before is None:
            target.unlink(missing_ok=True)
            return f"Removed {target.name}; it didn't exist before."
        target.write_text(before, encoding="utf-8")
        return f"Put back the earlier contents of {target.name}."
    return run


def _undo_delete(original: Path):
    def run() -> str:
        if sys.platform == "win32":
            try:
                import win32com.client
                bin_ = win32com.client.Dispatch("Shell.Application").NameSpace(10)
                for item in bin_.Items():
                    if (str(item.Name).lower() == original.name.lower()
                            and str(bin_.GetDetailsOf(item, 1)).lower() == str(original.parent).lower()):
                        item.InvokeVerb("undelete")
                        return f"{original.name} is restored from the Recycle Bin."
            except Exception as e:
                print(f"[files] Recycle Bin restore failed: {e}")
        return f"{original.name} is in the Recycle Bin; restore it from there."
    return run


def _snapshot(target: Path) -> tuple[bool, str | None]:
    """(can undo, previous text or None if the file didn't exist)."""
    if not target.exists():
        return True, None
    try:
        if target.stat().st_size > _UNDO_TEXT_LIMIT:
            return False, None
        return True, target.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return False, None


# ── Actions ──────────────────────────────────────────────────────────────────

def list_dir(a: dict) -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if not target.is_dir():
        raise FileError(f"{target.name} isn't a folder.")
    entries = sorted((p for p in target.iterdir() if not p.name.startswith(".")),
                     key=lambda p: (not p.is_dir(), p.name.lower()))
    if not entries:
        return f"{target.name} is empty."
    lines = [f"{target.name} has {len(entries)} items:"]
    for p in entries[:200]:
        lines.append(f"  {p.name}/" if p.is_dir() else f"  {p.name}  ({_size(p.stat().st_size)})")
    if len(entries) > 200:
        lines.append(f"  ...and {len(entries) - 200} more")
    return "\n".join(lines)


def create_file(a: dict) -> str:
    return write(a, verb="Created")


def create_folder(a: dict) -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if target.exists():
        return f"{target.name} already exists."
    target.mkdir(parents=True)
    push_undo(f"created folder {target.name}", _undo_remove(target))
    return f"Created the folder {target.name} in {target.parent.name}."


def delete(a: dict) -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if not target.exists():
        raise FileError(f"I can't find {target.name}.")
    if _protected(target):
        raise FileError(f"{target.name} is one of your main folders, so I won't delete it.")
    try:
        from send2trash import send2trash
    except ImportError:
        raise FileError("The Recycle Bin helper (send2trash) isn't installed, so I won't delete anything.")
    send2trash(str(target))
    push_undo(f"deleted {target.name}", _undo_delete(target))
    return f"Moved {target.name} to the Recycle Bin."


def _destination(a: dict, src: Path) -> Path:
    if not a.get("destination"):
        raise FileError("Where should it go?")
    dst = resolve(a["destination"])
    if dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        raise FileError(f"There's already a {dst.name} in {dst.parent.name}.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    return dst


def move(a: dict) -> str:
    src = resolve(a.get("path"), a.get("name", ""))
    if not src.exists():
        raise FileError(f"I can't find {src.name}.")
    dst = _destination(a, src)
    shutil.move(str(src), str(dst))
    push_undo(f"moved {src.name} to {dst.parent.name}", _undo_put_back(src, dst))
    return f"Moved {src.name} to {dst.parent.name}."


def copy(a: dict) -> str:
    src = resolve(a.get("path"), a.get("name", ""))
    if not src.exists():
        raise FileError(f"I can't find {src.name}.")
    dst = _destination(a, src)
    (shutil.copytree if src.is_dir() else shutil.copy2)(str(src), str(dst))

    def undo_copy(copy_path=dst) -> str:
        if not copy_path.exists():
            return "The copy is already gone."
        shutil.rmtree(copy_path) if copy_path.is_dir() else copy_path.unlink()
        return f"Removed the copy from {copy_path.parent.name}."
    push_undo(f"copied {src.name} to {dst.parent.name}", undo_copy)
    return f"Copied {src.name} to {dst.parent.name}."


def rename(a: dict) -> str:
    src = resolve(a.get("path"), a.get("name", ""))
    new_name = str(a.get("new_name") or "").strip()
    if not src.exists():
        raise FileError(f"I can't find {src.name}.")
    if not new_name or any(c in new_name for c in '\\/:*?"<>|'):
        raise FileError("That isn't a usable file name.")
    if "." not in new_name and src.suffix:
        new_name += src.suffix                      # "rename it to notes" keeps .txt
    dst = src.with_name(new_name)
    if dst.exists():
        raise FileError(f"There's already a {new_name} there.")
    src.rename(dst)
    push_undo(f"renamed {src.name} to {new_name}", _undo_put_back(src, dst))
    return f"Renamed {src.name} to {new_name}."


def read(a: dict) -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if not target.is_file():
        raise FileError(f"I can't find the file {target.name}.")
    limit = 4000
    with open(target, encoding="utf-8", errors="replace") as fh:
        text = fh.read(limit + 1)
    if len(text) > limit:
        text = text[:limit] + f"\n\n[Showing the first {limit} characters of {_size(target.stat().st_size)}.]"
    return text or f"{target.name} is empty."


def write(a: dict, verb: str = "") -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if target.is_dir():
        raise FileError(f"{target.name} is a folder; give a file name.")
    undoable, before = _snapshot(target)
    existed = target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    append = bool(a.get("append"))
    with open(target, "a" if append else "w", encoding="utf-8") as fh:
        fh.write(str(a.get("content") or ""))
    if undoable:
        push_undo(f"wrote {target.name}", _undo_contents(target, before))
    word = verb or ("Added to" if append else ("Updated" if existed else "Created"))
    note = "" if undoable else " The old version was too large to keep, so this can't be undone."
    return f"{word} {target.name} in {target.parent.name}.{note}"


def find(a: dict) -> str:
    root = resolve(a.get("path") or "home")
    name = str(a.get("name") or "").lower()
    ext = str(a.get("extension") or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if not name and not ext:
        raise FileError("Tell me a name or a file type to look for.")
    limit = max(1, min(int(a.get("max_results") or 20), 50))
    hits = [p for p in _walk(root)
            if (not name or name in p.name.lower()) and (not ext or p.suffix.lower() == ext)]
    hits.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    if not hits:
        return f"I didn't find {name or ext} in {root.name}."
    lines = [f"Found {len(hits)} match{'es' if len(hits) != 1 else ''}, newest first:"]
    lines += [f"  {p.name}  ({_size(p.stat().st_size)})  in {p.parent}" for p in hits[:limit]]
    return "\n".join(lines)


def largest(a: dict) -> str:
    root = resolve(a.get("path") or "downloads")
    count = max(1, min(int(a.get("count") or 10), 50))
    sized = []
    for p in _walk(root):
        try:
            sized.append((p.stat().st_size, p))
        except OSError:
            continue
    sized.sort(key=lambda t: t[0], reverse=True)
    if not sized:
        return f"There are no files in {root.name}."
    lines = [f"Largest files in {root.name}:"]
    lines += [f"  {_size(s):>9}  {p.name}  ({p.parent})" for s, p in sized[:count]]
    return "\n".join(lines)


def disk_usage(a: dict) -> str:
    root = resolve(a.get("path") or "home")
    u = shutil.disk_usage(root)
    return (f"Drive {root.anchor}: {_size(u.free)} free of {_size(u.total)} "
            f"({u.used / u.total:.0%} used).")


def info(a: dict) -> str:
    target = resolve(a.get("path"), a.get("name", ""))
    if not target.exists():
        raise FileError(f"I can't find {target.name}.")
    st = target.stat()
    kind = "Folder" if target.is_dir() else (target.suffix.lstrip(".").upper() or "File") + " file"
    return "\n".join([
        f"{target.name}",
        f"  Type: {kind}",
        f"  Size: {_size(st.st_size)}",
        f"  Location: {target.parent}",
        f"  Created: {datetime.fromtimestamp(st.st_ctime):%d %b %Y %H:%M}",
        f"  Modified: {datetime.fromtimestamp(st.st_mtime):%d %b %Y %H:%M}",
    ])


def organize_desktop(a: dict | None = None) -> str:
    desk = folder("desktop")
    moves: list[tuple[Path, Path]] = []
    clashes = 0
    for item in list(desk.iterdir()):
        if item.is_dir() or item.name.startswith(".") or item.suffix.lower() in _LEAVE_ON_DESKTOP:
            continue
        group = next((g for g, exts in _FILE_GROUPS.items() if item.suffix.lower() in exts), "Other files")
        dst = desk / group / item.name
        if dst.exists():
            clashes += 1
            continue
        dst.parent.mkdir(exist_ok=True)
        shutil.move(str(item), str(dst))
        moves.append((item, dst))

    if not moves:
        return "The desktop is already tidy." + (f" {clashes} file(s) clash with names in the folders." if clashes else "")

    def undo_all(done=tuple(moves)) -> str:
        back = 0
        for original, now_at in done:
            if now_at.exists() and not original.exists():
                shutil.move(str(now_at), str(original))
                back += 1
        for group_dir in {d.parent for _o, d in done}:
            if group_dir.exists() and not any(group_dir.iterdir()):
                group_dir.rmdir()
        return f"Put {back} file(s) back on the desktop."
    push_undo(f"tidied the desktop ({len(moves)} files)", undo_all)

    counts: dict[str, int] = {}
    for _o, d in moves:
        counts[d.parent.name] = counts.get(d.parent.name, 0) + 1
    summary = ", ".join(f"{n} into {g}" for g, n in sorted(counts.items(), key=lambda t: -t[1]))
    extra = f" {clashes} file(s) were left because the name was taken." if clashes else ""
    return f"Tidied the desktop: {summary}.{extra}"


ACTIONS = {
    "list": list_dir, "create_file": create_file, "create_folder": create_folder,
    "delete": delete, "move": move, "copy": copy, "rename": rename, "read": read,
    "write": write, "find": find, "largest": largest, "disk_usage": disk_usage,
    "info": info, "organize_desktop": organize_desktop,
}


def file_controller(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    args = dict(parameters or {})
    action = str(args.get("action") or "").strip().lower()
    handler = ACTIONS.get(action)
    if handler is None:
        return f"I can't do '{action}' with files. I can: {', '.join(ACTIONS)}."
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[files] {action} {args.get('name') or args.get('path') or ''}".rstrip())
        except Exception:
            pass
    try:
        return handler(args)
    except FileError as e:
        return str(e)
    except PermissionError:
        return "Windows didn't allow that; the file may be open in another app."
    except Exception as e:
        return f"That didn't work: {e}"


TOOL = {
    "name": "file_controller",
    "description": "Manages files and folders: list, create, delete, move, copy, rename, read, write, find, disk usage.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "list | create_file | create_folder | delete | move | copy | rename | read | write | find | largest | disk_usage | organize_desktop | info"},
            "path": {"type": "STRING", "description": "File/folder path or shortcut: desktop, downloads, documents, home"},
            "destination": {"type": "STRING", "description": "Destination path for move/copy"},
            "new_name": {"type": "STRING", "description": "New name for rename"},
            "content": {"type": "STRING", "description": "Content for create_file/write"},
            "name": {"type": "STRING", "description": "File name to search for"},
            "extension": {"type": "STRING", "description": "File extension to search (e.g. .pdf)"},
            "count": {"type": "INTEGER", "description": "Number of results for largest"},
        },
        "required": ["action"],
    },
    "handler": file_controller,
}
