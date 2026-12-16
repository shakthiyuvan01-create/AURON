"""Open an app, a website, or a Windows settings page by name.

On Windows, AURON looks the name up in the same list the Start menu uses
(``Get-StartApps``), so anything the user can find by pressing the Windows
key works: desktop programs, Store apps and PWAs. It is launched through
``shell:AppsFolder``, the way the Start menu itself does it, which needs no
paths. If an app is already running it is brought to the front instead of
starting a second copy.
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_INDEX_TTL = 600          # seconds before the Start menu list is read again

WEBSITES = {
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "google": "https://www.google.com",
    "google drive": "https://drive.google.com",
    "chatgpt": "https://chatgpt.com",
    "github": "https://github.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "linkedin": "https://www.linkedin.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in",
}

# Used only when the desktop app isn't installed.
WEB_VERSIONS = {
    "whatsapp": "https://web.whatsapp.com",
    "telegram": "https://web.telegram.org",
    "spotify": "https://open.spotify.com",
    "discord": "https://discord.com/app",
    "slack": "https://app.slack.com",
    "teams": "https://teams.microsoft.com",
    "microsoft teams": "https://teams.microsoft.com",
    "word": "https://www.office.com/launch/word",
    "excel": "https://www.office.com/launch/excel",
    "powerpoint": "https://www.office.com/launch/powerpoint",
    "notion": "https://www.notion.so",
    "figma": "https://www.figma.com/files",
}

# Names people say that aren't the Start menu name, or that Windows runs directly.
BUILT_IN = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "my files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "wifi settings": "ms-settings:network-wifi",
    "bluetooth settings": "ms-settings:bluetooth",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
}

SPOKEN_NAMES = {
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "chrome": "google chrome",
    "edge": "microsoft edge",
    "word": "word",
    "excel": "excel",
    "powerpoint": "powerpoint",
    "teams": "microsoft teams",
}

# Opening these again usually means "a new window", so they are never just focused.
_BROWSERS = {"google chrome", "chrome", "microsoft edge", "edge", "firefox", "brave", "opera"}

_index: list[tuple[str, str]] = []
_index_time = 0.0
_index_lock = threading.Lock()


def _start_menu_apps(refresh: bool = False) -> list[tuple[str, str]]:
    """[(name, app id)] from the Start menu, cached for a few minutes."""
    global _index, _index_time
    with _index_lock:
        if _index and not refresh and time.monotonic() - _index_time < _INDEX_TTL:
            return _index
        try:
            out = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                 "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                capture_output=True, text=True, encoding="utf-8", timeout=20, creationflags=_NO_WINDOW,
            ).stdout
            rows = json.loads(out or "[]")
            rows = [rows] if isinstance(rows, dict) else rows
            _index = [(r["Name"], r["AppID"]) for r in rows if r.get("Name") and r.get("AppID")]
            _index_time = time.monotonic()
        except Exception as e:
            print(f"[open_app] couldn't read the Start menu: {e}")
        return _index


def warm_up() -> None:
    """Read the Start menu list in the background so the first request is fast."""
    if sys.platform == "win32":
        threading.Thread(target=_start_menu_apps, daemon=True).start()


def _score(wanted: str, name: str) -> float:
    name = name.lower()
    if name == wanted:
        return 1.0
    words = name.split()
    if wanted in words or name.startswith(wanted + " "):
        return 0.92
    if wanted in name:
        return 0.85 - 0.002 * len(name)        # prefer the shorter, more specific name
    return difflib.SequenceMatcher(None, wanted, name).ratio() * 0.8


def find_app(wanted: str) -> tuple[str, str] | None:
    """Best Start menu match for a spoken name, or None."""
    wanted = SPOKEN_NAMES.get(wanted, wanted)
    for attempt in (False, True):
        apps = _start_menu_apps(refresh=attempt)
        # Uninstallers and help links are almost never what the user meant.
        candidates = [(n, a) for n, a in apps if not any(w in n.lower() for w in ("uninstall", "readme", "help"))]
        if candidates:
            best = max(candidates, key=lambda item: _score(wanted, item[0]))
            if _score(wanted, best[0]) >= 0.62:
                return best
        if attempt is False and time.monotonic() - _index_time < 5:
            break        # the list was just read; reading it again won't help
    return None


def _start(target: str) -> bool:
    try:
        os.startfile(target)          # handles .exe names on PATH, URIs and shell: links
        return True
    except OSError:
        path = shutil.which(target)
        if path:
            subprocess.Popen([path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def _focus_running(name: str) -> str | None:
    try:
        from core import appidentity
        for match in appidentity.running(name)[:3]:
            if appidentity.focus(match):
                return match.label
    except Exception as e:
        print(f"[open_app] focus check skipped: {e}")
    return None


def launch(name: str) -> str:
    wanted = " ".join(name.lower().split())
    if wanted.startswith(("http://", "https://", "www.")):
        webbrowser.open(wanted if "://" in wanted else f"https://{wanted}", new=2)
        return f"Opened {name}."
    if wanted in WEBSITES:
        webbrowser.open(WEBSITES[wanted], new=2)
        return f"Opened {name} in the browser."
    if wanted not in _BROWSERS and SPOKEN_NAMES.get(wanted, wanted) not in _BROWSERS:
        label = _focus_running(name)
        if label:
            return f"{label} was already open, so I brought it to the front."
    if wanted in BUILT_IN and _start(BUILT_IN[wanted]):
        return f"Opened {name}."
    if sys.platform == "win32":
        hit = find_app(wanted)
        if hit and _start(f"shell:AppsFolder\\{hit[1]}"):
            return f"Opened {hit[0]}."
    elif sys.platform == "darwin":
        if subprocess.run(["open", "-a", name], capture_output=True).returncode == 0:
            return f"Opened {name}."
    if _start(wanted) or _start(wanted.replace(" ", "")):
        return f"Opened {name}."
    if wanted in WEB_VERSIONS:
        webbrowser.open(WEB_VERSIONS[wanted], new=2)
        return f"{name} isn't installed, so I opened its web version."
    return f"I couldn't find an app called {name} on this computer."


def open_app(parameters=None, response=None, player=None, session_memory=None) -> str:
    name = str((parameters or {}).get("app_name") or "").strip()
    if not name:
        return "Which app should I open?"
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[open_app] {name}")
        except Exception:
            pass
    try:
        return launch(name)
    except Exception as e:
        return f"I couldn't open {name}: {e}"


warm_up()

TOOL = {
    "name": "open_app",
    "description": "Opens any application on the computer. Use this whenever the user asks to open, launch, or start any app, website, or program. Always call this tool — never just say you opened it.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {"type": "STRING", "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"},
        },
        "required": ["app_name"],
    },
    "handler": open_app,
}
