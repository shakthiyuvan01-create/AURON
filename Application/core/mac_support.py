"""
core/mac_support.py — macOS versions of the few things AURON otherwise does
through Windows-only APIs.

Everything here uses what every Mac already has (``open``, ``osascript``,
``say``, launchd, and CoreGraphics through ctypes), so no extra package is
needed. Every function is safe to call on any system: off macOS it does
nothing and returns a falsy value, so callers can try the Mac route first and
carry on with their own fallback.

Some of these need a permission the user grants once in System Settings
→ Privacy & Security:
    * Accessibility      — reading another app's window title, typing, clicking
    * Automation         — telling Music / Spotify / System Events what to do
    * Input Monitoring   — push-to-talk on a key other than a modifier
    * Screen Recording   — screenshots and screen vision
macOS asks for them itself the first time AURON uses each one.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import plistlib
import subprocess
import sys
from pathlib import Path

IS_MAC = sys.platform == "darwin"

APP_NAME = "AURON"
# Kept from the IRA days on purpose: macOS ties microphone, camera and
# accessibility permissions to this id, so changing it would reset them.
BUNDLE_ID = "com.ira.assistant"


# ── Folders ─────────────────────────────────────────────────────────────────

def data_dir() -> Path:
    """~/Library/Application Support/AURON — where a Mac app keeps its own data."""
    from core.legacy_name import adopt_legacy_dir
    return adopt_legacy_dir(Path.home() / "Library" / "Application Support" / APP_NAME)


# ── Small wrappers ──────────────────────────────────────────────────────────

def osascript(script: str, timeout: float = 8.0) -> str | None:
    """Run AppleScript; return its output, or None when it failed."""
    if not IS_MAC:
        return None
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True,
                           text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _as_string(text: str) -> str:
    """Quote text for an AppleScript string literal."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def startfile(path, operation: str | None = None, *args, **kwargs) -> None:
    """os.startfile for macOS: open a file, folder, app or URL with ``open``."""
    target = os.fspath(path)
    cmd = ["open"]
    if operation in ("edit",):
        cmd.append("-t")
    subprocess.Popen(cmd + [target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install_shims() -> None:
    """Make ``os.startfile`` work on macOS.

    About a dozen of AURON's actions open a finished file (a PDF, a document, a
    website) with ``os.startfile``, which exists only on Windows. On a Mac it
    is filled in with ``open``, which does the same thing.
    """
    if IS_MAC and not hasattr(os, "startfile"):
        os.startfile = startfile  # type: ignore[attr-defined]


# ── Dialogs and notifications ───────────────────────────────────────────────

def message_box(text: str, title: str = APP_NAME) -> bool:
    return osascript(
        f"display alert {_as_string(title)} message {_as_string(text)} as critical",
        timeout=600) is not None


def notify(title: str, message: str) -> bool:
    return osascript(
        f"display notification {_as_string(message)} with title {_as_string(title)}"
    ) is not None


# ── Media keys / music ──────────────────────────────────────────────────────

_PLAYERS = ("Spotify", "Music")


def _running_player() -> str | None:
    for app in _PLAYERS:
        if osascript(f'application {_as_string(app)} is running') == "true":
            return app
    return None


def media_key(key: str, times: int = 1) -> bool:
    """The Mac version of pressing a media key.

    Play/pause, next and previous go to Spotify or Apple Music, whichever is
    running (Music is started when neither is). Volume and mute change the
    system output volume.
    """
    if not IS_MAC:
        return False
    if key in ("volume_up", "volume_down"):
        step = 2 * max(1, times) * (1 if key == "volume_up" else -1)
        return osascript(
            "set v to output volume of (get volume settings)\n"
            f"set volume output volume (v + ({step}))") is not None
    if key == "mute":
        return osascript(
            "set volume output muted (not (output muted of (get volume settings)))"
        ) is not None
    verb = {"play_pause": "playpause", "next": "next track",
            "previous": "previous track", "stop": "pause"}.get(key)
    if not verb:
        return False
    app = _running_player() or "Music"
    ok = True
    for _ in range(max(1, times)):
        ok = osascript(f"tell application {_as_string(app)} to {verb}") is not None and ok
    return ok


def spotify_installed() -> bool:
    return IS_MAC and any(p.exists() for p in (
        Path("/Applications/Spotify.app"), Path.home() / "Applications" / "Spotify.app"))


# ── Wallpaper ───────────────────────────────────────────────────────────────

def set_wallpaper(path) -> bool:
    if not IS_MAC:
        return False
    p = Path(path).resolve()
    return osascript(
        'tell application "System Events" to tell every desktop to set picture to '
        f'POSIX file {_as_string(str(p))}') is not None


# ── Front window ────────────────────────────────────────────────────────────

def frontmost_window() -> tuple[str, str]:
    """(app name, window title) of the window in front, or ("", "").

    The title needs Accessibility permission; without it only the app name
    comes back.
    """
    if not IS_MAC:
        return "", ""
    out = osascript(
        'tell application "System Events"\n'
        '  set p to first application process whose frontmost is true\n'
        '  set n to name of p\n'
        '  set t to ""\n'
        '  try\n'
        '    set t to name of front window of p\n'
        '  end try\n'
        'end tell\n'
        'return n & linefeed & t', timeout=3)
    if not out:
        return "", ""
    app, _, title = out.partition("\n")
    return app.strip(), title.strip()


# ── Key state (push-to-talk, Esc to stop) ───────────────────────────────────

# Windows virtual-key codes AURON uses → macOS key codes (one or more: left/right).
_VK_TO_MAC: dict[int, tuple[int, ...]] = {
    0x11: (59, 62),     # Ctrl (left, right)
    0xA3: (62,),        # Right Ctrl
    0x12: (58, 61),     # Alt / Option
    0x20: (49,),        # Space
    0x14: (57,),        # Caps Lock
    0x1B: (53,),        # Esc
    0x77: (100,),       # F8
    0x78: (101,),       # F9
}

_cg = None


def _coregraphics():
    global _cg
    if _cg is None:
        _cg = False
        try:
            lib = ctypes.cdll.LoadLibrary(
                ctypes.util.find_library("ApplicationServices")
                or "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            lib.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
            lib.CGEventSourceKeyState.restype = ctypes.c_bool
            _cg = lib
        except Exception:
            _cg = False
    return _cg or None


def key_state_reader():
    """A function vk -> bool that says whether that key is held, or None.

    Takes Windows virtual-key codes so callers can keep one key table.
    """
    if not IS_MAC:
        return None
    lib = _coregraphics()
    if lib is None:
        return None

    def is_down(vk: int) -> bool:
        codes = _VK_TO_MAC.get(int(vk), ())
        # 1 = kCGEventSourceStateHIDSystemState: the keyboard, whatever app has focus.
        return any(lib.CGEventSourceKeyState(1, c) for c in codes)

    return is_down


# ── Start at login (LaunchAgent) ────────────────────────────────────────────

def _launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"


def autostart_enabled() -> bool:
    return IS_MAC and _launch_agent_path().exists()


def _launch_command() -> list[str]:
    """How to start AURON again: the .app when packaged, else the venv's python."""
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        for parent in exe.parents:
            if parent.suffix == ".app":
                return ["/usr/bin/open", "-a", str(parent)]
        return [str(exe)]
    launcher = Path(__file__).resolve().parent.parent / "launch_auron.pyw"
    return [str(exe), str(launcher)]


def set_autostart(enabled: bool) -> bool:
    """Turn start-at-login on or off. Returns the new state."""
    if not IS_MAC:
        return False
    path = _launch_agent_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as f:
            plistlib.dump({
                "Label": BUNDLE_ID,
                "ProgramArguments": _launch_command(),
                "RunAtLoad": True,
                "ProcessType": "Interactive",
            }, f)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    return autostart_enabled()


# ── Speech (last-resort voice) ──────────────────────────────────────────────

def say_command(text: str, speed: float = 1.0) -> list[str] | None:
    """Command line for macOS's built-in ``say`` voice at ``speed`` (1.0 = normal)."""
    if not IS_MAC:
        return None
    wpm = int(max(90, min(500, 185 * float(speed or 1.0))))
    return ["say", "-r", str(wpm), text]


# ── Reminders (one-shot LaunchAgent) ────────────────────────────────────────

def schedule_reminder(when, message: str) -> tuple[bool, str]:
    """Show a notification with a chime at ``when``, even if AURON is closed.

    launchd has no "run once at this date" trigger, so the job fires on the
    month/day/hour/minute and then removes itself. A reminder whose time
    passed while the Mac was asleep fires when it wakes up.
    """
    if not IS_MAC:
        return False, "not macOS"
    import shlex
    label = f"{BUNDLE_ID}.reminder.{when:%Y%m%d%H%M%S}"
    plist = Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    note = (f"display notification {_as_string(message)} with title "
            f"{_as_string('AURON reminder')} sound name \"Glass\"")
    script = (f"/usr/bin/osascript -e {shlex.quote(note)}; "
              f"/bin/rm -f {shlex.quote(str(plist))}; "
              f"/bin/launchctl remove {shlex.quote(label)}")
    plist.parent.mkdir(parents=True, exist_ok=True)
    with open(plist, "wb") as f:
        plistlib.dump({
            "Label": label,
            "ProgramArguments": ["/bin/sh", "-c", script],
            "StartCalendarInterval": {"Month": when.month, "Day": when.day,
                                      "Hour": when.hour, "Minute": when.minute},
        }, f)
    r = subprocess.run(["launchctl", "load", "-w", str(plist)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        plist.unlink(missing_ok=True)
        return False, (r.stderr or r.stdout or "launchctl failed").strip()
    return True, label
