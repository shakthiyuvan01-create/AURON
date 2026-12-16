"""Named desktop setups: "save my workspace as coding", "bring back coding".

A setup records the programs that have a visible window, the tabs Chrome and
Edge last saved to disk, and the folders VS Code has open. Restoring reopens
whatever is not already running. Setups are stored in the user's data folder
(config/workspace_snapshots.json), keyed by name.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Iterable

from core.user_paths import get_user_data_dir

MAX_TABS_SAVED = 20
MAX_TABS_REOPENED = 8

# Programs that are part of Windows, AURON itself, or helpers nobody "opens".
_SKIP_PROGRAMS = {
    "explorer.exe", "applicationframehost.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "searchhost.exe", "textinputhost.exe",
    "lockapp.exe", "systemsettings.exe", "conhost.exe", "cmd.exe", "powershell.exe",
    "pwsh.exe", "windowsterminal.exe", "python.exe", "pythonw.exe", "ollama.exe",
    "llama-server.exe", "rtkauduservice64.exe", "securityhealthsystray.exe",
}
_SYSTEM_DIRS = ("\\windows\\system32\\", "\\windows\\syswow64\\", "\\windows\\systemapps\\")
_BROWSERS_AND_EDITORS = ("chrome.exe", "msedge.exe", "code.exe")
_NOISE_URLS = re.compile(
    r"(google\.[a-z.]+/search\?|accounts\.google|gstatic|doubleclick|googletagmanager|"
    r"google-analytics|login\.live|microsoftonline|chrome-extension:|edge:|chrome:)", re.I)
_URL_BYTES = re.compile(rb"https?://[\w.\-~:/?#\[\]@!$&'()*+,;=%]{6,}")

_lock = threading.Lock()


def _store() -> Path:
    return get_user_data_dir() / "config" / "workspace_snapshots.json"


def _load() -> dict:
    try:
        data = json.loads(_store().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = _store()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# -- what is open right now --------------------------------------------------

def _pids_with_windows() -> set[int] | None:
    if sys.platform != "win32":
        return None
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found: set[int] = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.add(pid.value)
        return True

    user32.EnumWindows(visit, 0)
    return found


def open_programs() -> list[dict]:
    import psutil
    windowed = _pids_with_windows()
    programs: dict[str, dict] = {}
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        exe = proc.info.get("exe") or ""
        name = (proc.info.get("name") or "").lower()
        if not exe or name in _SKIP_PROGRAMS or exe.lower() in programs:
            continue
        if windowed is not None and proc.info["pid"] not in windowed:
            continue
        if any(d in exe.lower() for d in _SYSTEM_DIRS):
            continue
        try:
            cwd = proc.cwd()
        except Exception:
            cwd = ""
        programs[exe.lower()] = {"name": name, "exe_path": exe, "cwd": cwd,
                                 "title": Path(exe).stem}
    return list(programs.values())


def _session_urls(session_dirs: Iterable[Path]) -> list[str]:
    """URLs from a Chromium browser's newest session files (best effort)."""
    for folder in session_dirs:
        if not folder.is_dir():
            continue
        newest = sorted(folder.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)[:3]
        urls: dict[str, None] = {}
        for f in newest:
            try:
                blob = f.read_bytes()
            except OSError:
                continue
            for raw in _URL_BYTES.findall(blob):
                url = raw.decode("utf-8", "ignore")
                if not _NOISE_URLS.search(url):
                    urls.setdefault(url)
        if urls:
            return list(urls)[:MAX_TABS_SAVED]
    return []


def _local(*parts: str) -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")).joinpath(*parts)


def chrome_tabs() -> list[str]:
    return _session_urls([_local("Google", "Chrome", "User Data", "Default", "Sessions")])


def edge_tabs() -> list[str]:
    return _session_urls([_local("Microsoft", "Edge", "User Data", "Default", "Sessions")])


def vscode_folders() -> list[str]:
    storage = Path(os.environ.get("APPDATA", "")) / "Code" / "User" / "globalStorage" / "storage.json"
    try:
        state = json.loads(storage.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    folders = []
    for uri in (state.get("profileAssociations", {}).get("workspaces") or {}):
        if not uri.startswith("file:///"):
            continue
        path = urllib.parse.unquote(uri[len("file:///"):])
        path = os.path.normpath(path)
        if Path(path).exists():
            folders.append(path)
    return folders


# -- save / restore ----------------------------------------------------------

def save(name: str, notes: str = "") -> dict:
    name = name.strip() or "My workspace"
    now = time.time()
    entry = {
        "name": name,
        "created_at": now,
        "created_str": time.strftime("%Y-%m-%d %H:%M", time.localtime(now)),
        "apps": open_programs(),
        "chrome_tabs": chrome_tabs(),
        "edge_tabs": edge_tabs(),
        "vscode_workspaces": vscode_folders(),
        "notes": notes,
    }
    with _lock:
        data = _load()
        data[name] = entry
        _save(data)
    return entry


def _find(name: str, data: dict) -> str | None:
    wanted = name.strip().casefold()
    if not wanted:
        return None
    for key in data:
        if key.casefold() == wanted:
            return key
    return next((k for k in data if wanted in k.casefold()), None)


def _browser(exe_name: str) -> str | None:
    env = os.environ
    vendor = "Google/Chrome" if exe_name == "chrome.exe" else "Microsoft/Edge"
    for root in (env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)"), env.get("LOCALAPPDATA")):
        if root and (Path(root) / vendor / "Application" / exe_name).is_file():
            return str(Path(root) / vendor / "Application" / exe_name)
    return shutil.which(exe_name)


def _launch(args: list[str], cwd: str | None = None) -> bool:
    try:
        subprocess.Popen(args, cwd=cwd if cwd and Path(cwd).is_dir() else None,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def restore(name: str) -> dict:
    import psutil
    data = _load()
    key = _find(name, data)
    if key is None:
        return {"ok": False, "message": f"I don't have a workspace called '{name}'."}
    entry = data[key]
    running = set()
    for p in psutil.process_iter(["exe"]):
        if p.info.get("exe"):
            running.add(p.info["exe"].lower())
    opened: list[str] = []

    for exe_name, label, tabs in (("chrome.exe", "Chrome", entry.get("chrome_tabs") or []),
                                  ("msedge.exe", "Edge", entry.get("edge_tabs") or [])):
        exe = _browser(exe_name) if tabs else None
        if exe and _launch([exe, "--new-window", *tabs[:MAX_TABS_REOPENED]]):
            opened.append(f"{label} ({min(len(tabs), MAX_TABS_REOPENED)} tabs)")

    code = shutil.which("code") or shutil.which("code.cmd")
    for folder in entry.get("vscode_workspaces") or []:
        if code and Path(folder).exists() and _launch([code, folder]):
            opened.append(f"VS Code ({Path(folder).name})")

    for app in entry.get("apps") or []:
        exe = app.get("exe_path") or ""
        if (not exe or exe.lower() in running or not Path(exe).is_file()
                or Path(exe).name.lower() in _BROWSERS_AND_EDITORS):
            continue
        if _launch([exe], app.get("cwd")):
            opened.append(app.get("title") or Path(exe).stem)

    return {"ok": True, "name": key, "opened": opened}


def delete(name: str) -> bool:
    with _lock:
        data = _load()
        key = _find(name, data)
        if key is None or key.casefold() != name.strip().casefold():
            return False
        del data[key]
        _save(data)
    return True


# -- tool --------------------------------------------------------------------

def workspace_snapshot(parameters: dict | None = None, player=None) -> str:
    args = parameters or {}
    action = str(args.get("action") or "list").strip().lower()
    name = str(args.get("name") or "").strip()

    if action == "save":
        e = save(name, str(args.get("notes") or ""))
        tabs = len(e["chrome_tabs"]) + len(e["edge_tabs"])
        return (f"Saved '{e['name']}': {len(e['apps'])} apps, {tabs} browser tabs, "
                f"{len(e['vscode_workspaces'])} VS Code folders.")
    if action == "restore":
        if not name:
            return "Which workspace should I bring back?"
        r = restore(name)
        if not r["ok"]:
            return r["message"]
        what = ", ".join(r["opened"]) or "nothing new; it was all open already"
        return f"Restored '{r['name']}': {what}."
    if action == "delete":
        return f"Deleted '{name}'." if name and delete(name) else f"No workspace named '{name}'."

    saved = _load()
    if not saved:
        return "No saved workspaces yet. Say 'save my workspace as' and a name."
    listing = "; ".join(f"{k} ({v.get('created_str', '')})" for k, v in sorted(saved.items()))
    return f"Saved workspaces: {listing}"


TOOL = {
    "name": "workspace_snapshot",
    "description": (
        "Save the current desktop setup (open apps, Chrome and Edge tabs, VS Code folders) "
        "under a name, and restore it later. Also lists or deletes saved setups."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "save | restore | list | delete"},
            "name": {"type": "STRING", "description": "Workspace name, e.g. study or coding"},
            "notes": {"type": "STRING", "description": "Optional note when saving"},
        },
        "required": ["action"],
    },
    "handler": workspace_snapshot,
}
