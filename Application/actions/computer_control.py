"""Keyboard, mouse, clipboard and screen actions for the AI.

Mouse actions go through ``core.mouse_control``, so they only run while the
person has switched computer control on, stay on the screen, and stop if the
cursor is thrown into a corner. Keyboard actions use PyAutoGUI. Text with
characters PyAutoGUI can't type (Telugu, emoji, accents) or longer text is
pasted through the clipboard instead, and the clipboard is put back after.

``screen_find`` / ``screen_click`` ask Gemini where something is on a fresh
screenshot, using Gemini's 0-1000 coordinate grid, and convert that to
screen pixels.
"""
from __future__ import annotations

from core import app_paths as _app_paths
import ctypes
import io
import json
import random
import re
import secrets
import string
import subprocess
import sys
import time
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TYPE_DIRECTLY_MAX = 40          # longer text is pasted
_MAX_WAIT = 30.0


class ControlError(Exception):
    pass


def _keys():
    try:
        import pyautogui
    except ImportError:
        raise ControlError("Keyboard control needs PyAutoGUI (pip install pyautogui).")
    pyautogui.FAILSAFE = True
    return pyautogui


def _mouse():
    from core import mouse_control
    return mouse_control


def _short(text: str) -> str:
    return text if len(text) <= 60 else text[:57] + "..."


# ── Clipboard (Win32, no extra package) ──────────────────────────────────────

def clipboard_text() -> str:
    try:
        import pyperclip
        return pyperclip.paste() or ""
    except Exception:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                             capture_output=True, text=True, encoding="utf-8", creationflags=_NO_WINDOW)
        return (out.stdout or "").rstrip("\r\n")


def set_clipboard(text: str) -> None:
    try:
        import pyperclip
        pyperclip.copy(text)
        return
    except Exception:
        pass
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", "$input | Set-Clipboard"],
                   input=text, text=True, encoding="utf-8", creationflags=_NO_WINDOW, check=False)


def paste_text(text: str) -> None:
    """Paste text at the cursor, then restore what was on the clipboard."""
    before = clipboard_text()
    set_clipboard(text)
    time.sleep(0.05)
    _keys().hotkey("ctrl", "v")
    time.sleep(0.15)
    set_clipboard(before)


def type_text(text: str, clear_first: bool = False) -> str:
    if not text:
        raise ControlError("There's no text to type.")
    keys = _keys()
    if clear_first:
        keys.hotkey("ctrl", "a")
        keys.press("delete")
    if len(text) > _TYPE_DIRECTLY_MAX or not text.isascii():
        paste_text(text)
    else:
        keys.write(text, interval=0.02)
    return f"Typed \"{_short(text)}\"."


# ── Windows ──────────────────────────────────────────────────────────────────

def focus_window(title: str) -> str:
    """Bring the first visible window whose title contains `title` to the front."""
    if sys.platform == "darwin":
        from core import mac_support
        name = title.strip()
        if not name:
            raise ControlError("Which window?")
        script = (
            'tell application "System Events"\n'
            f'  set hits to (name of every application process whose visible is true '
            f'and name contains {mac_support._as_string(name)})\n'
            '  if hits is {} then return ""\n'
            '  set frontmost of application process (item 1 of hits) to true\n'
            '  return item 1 of hits\n'
            'end tell')
        hit = mac_support.osascript(script)
        if not hit:
            raise ControlError(f"No open app matches '{name}'.")
        return f"Switched to {hit}."
    if sys.platform != "win32":
        raise ControlError("Focusing windows only works on Windows.")
    wanted = title.strip().lower()
    if not wanted:
        raise ControlError("Which window?")
    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if wanted in buf.value.lower():
                    found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(visit, 0)
    if not found:
        raise ControlError(f"No open window has \"{title}\" in its title.")
    hwnd, name = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                      # SW_RESTORE
    # Windows only lets the foreground app hand focus over; a tap of Alt makes
    # this process count as having had input, which unlocks SetForegroundWindow.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.2)
    return f"Brought \"{name}\" to the front."


# ── Screen ───────────────────────────────────────────────────────────────────

def screenshot(path: str | None = None) -> str:
    from actions.file_controller import folder, resolve
    image = _keys().screenshot()
    target = resolve(path) if path else folder("pictures") / f"Screenshot {time.strftime('%Y-%m-%d %H.%M.%S')}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(target))
    return f"Saved a screenshot to {target}."


def find_on_screen(description: str) -> tuple[int, int] | None:
    """Centre of the described element on the primary screen, or None."""
    if not description.strip():
        raise ControlError("Describe what to look for.")
    from actions.web_search import gemini_key_list
    keys = gemini_key_list()
    if not keys:
        raise ControlError("Finding things on screen needs a Gemini key.")
    from google import genai
    from google.genai import types

    shot = _keys().screenshot()
    width, height = shot.size
    buf = io.BytesIO()
    shot.save(buf, format="PNG")
    prompt = (f"Find this on the screenshot: {description}. Reply with JSON only: "
              '{"found": true, "point": [y, x]} where y and x are on a 0-1000 grid '
              '(0,0 is the top-left), or {"found": false} if it is not visible.')
    for key in keys:
        client = genai.Client(api_key=key)
        try:
            reply = client.models.generate_content(
                model="gemini-flash-latest",
                contents=[types.Part.from_bytes(data=buf.getvalue(), mime_type="image/png"), prompt])
        except Exception as e:
            if "429" in str(e):
                continue
            raise ControlError(f"The screen reader failed: {str(e)[:120]}")
        match = re.search(r"\{.*\}", reply.text or "", re.DOTALL)
        data = json.loads(match.group(0)) if match else {}
        if not data.get("found") or len(data.get("point") or []) != 2:
            return None
        y, x = data["point"]
        return round(float(x) / 1000 * width), round(float(y) / 1000 * height)
    raise ControlError("Every Gemini key is out of quota, so I can't look at the screen right now.")


# ── Form data ────────────────────────────────────────────────────────────────

_SAMPLE = {
    "first_name": ["Aarav", "Diya", "Kiran", "Meera", "Rohan", "Sana", "Vikram", "Anya"],
    "last_name": ["Rao", "Sharma", "Reddy", "Iyer", "Nair", "Gupta", "Das", "Khan"],
    "city": ["Hyderabad", "Bengaluru", "Chennai", "Pune", "Mumbai", "Delhi"],
    "street": ["MG Road", "Station Road", "Lake View", "Temple Street", "Park Lane"],
}


def sample_value(kind: str) -> str:
    """Made-up but realistic test data for filling forms."""
    k = kind.strip().lower().replace(" ", "_")
    pick = random.choice
    first, last = pick(_SAMPLE["first_name"]), pick(_SAMPLE["last_name"])
    values = {
        "first_name": first, "last_name": last, "name": f"{first} {last}",
        "email": f"{first.lower()}.{last.lower()}{random.randint(10, 999)}@example.com",
        "username": f"{first.lower()}{random.randint(100, 9999)}",
        "password": "".join(secrets.choice(string.ascii_letters + string.digits + "!@#$%") for _ in range(14)),
        "phone": f"+91 {random.randint(70000, 99999)} {random.randint(10000, 99999)}",
        "birthday": f"{random.randint(1, 28):02d}/{random.randint(1, 12):02d}/{random.randint(1975, 2004)}",
        "address": f"{random.randint(1, 400)}, {pick(_SAMPLE['street'])}",
        "zip_code": str(random.randint(500001, 560100)), "pincode": str(random.randint(500001, 560100)),
        "city": pick(_SAMPLE["city"]),
    }
    return values.get(k, f"test-{k}-{random.randint(1000, 9999)}")


def saved_detail(field: str) -> str:
    """A detail the person told AURON about themselves (from long-term memory)."""
    path = (_app_paths.memory_dir() / "long_term.json")
    try:
        identity = json.loads(path.read_text(encoding="utf-8")).get("identity", {})
    except (OSError, ValueError):
        identity = {}
    entry = identity.get(field.strip().lower())
    value = entry.get("value") if isinstance(entry, dict) else entry
    return str(value or "")


# ── Dispatch ─────────────────────────────────────────────────────────────────

def _point(a: dict) -> tuple[int, int] | None:
    if a.get("x") is None or a.get("y") is None:
        return None
    return int(a["x"]), int(a["y"])


def _click(a: dict, button: str = "left", clicks: int = 1) -> str:
    m = _mouse()
    where = _point(a)
    if where:
        m.move_to(*where, duration=0.15)
    return m.click(button, clicks)


def _screen_click(a: dict) -> str:
    where = find_on_screen(str(a.get("description") or ""))
    if not where:
        return f"I can't see \"{a.get('description')}\" on the screen."
    m = _mouse()
    m.move_to(*where, duration=0.2)
    m.click("left", 1)
    return f"Clicked \"{a.get('description')}\" at {where[0]}, {where[1]}."


def _hotkey(a: dict) -> str:
    raw = a.get("keys") or ""
    keys = [k.strip().lower() for k in (raw.split("+") if isinstance(raw, str) else raw) if str(k).strip()]
    if not keys:
        raise ControlError("Which keys?")
    _keys().hotkey(*keys)
    return f"Pressed {'+'.join(keys)}."


def _user_data(a: dict) -> str:
    field = str(a.get("field") or "name")
    return saved_detail(field) or f"I don't have your {field} saved. Tell me and I'll remember it."


ACTIONS = {
    "type": lambda a: type_text(str(a.get("text") or ""), clear_first=bool(a.get("clear_first", False))),
    "smart_type": lambda a: type_text(str(a.get("text") or ""), clear_first=bool(a.get("clear_first", True))),
    "paste": lambda a: (paste_text(str(a.get("text") or "")), f"Pasted \"{_short(str(a.get('text') or ''))}\".")[1],
    "copy": lambda a: clipboard_text() or "The clipboard is empty.",
    "clear_field": lambda a: (_keys().hotkey("ctrl", "a"), _keys().press("delete"), "Cleared the field.")[2],
    "hotkey": _hotkey,
    "press": lambda a: (_keys().press(str(a.get("key") or "enter").lower()), f"Pressed {a.get('key') or 'Enter'}.")[1],
    "click": lambda a: _click(a), "left_click": lambda a: _click(a),
    "double_click": lambda a: _click(a, clicks=2),
    "right_click": lambda a: _click(a, button="right"),
    "move": lambda a: _mouse().move_to(int(a.get("x") or 0), int(a.get("y") or 0)),
    "drag": lambda a: _mouse().drag_to(int(a.get("x2") or 0), int(a.get("y2") or 0),
                                       start=(int(a.get("x1") or 0), int(a.get("y1") or 0))),
    "scroll": lambda a: _mouse().scroll(str(a.get("direction") or "down"), int(a.get("amount") or 3)),
    "screenshot": lambda a: screenshot(a.get("path")),
    "screen_find": lambda a: (lambda p: f"{p[0]},{p[1]}" if p else "NOT_FOUND")(find_on_screen(str(a.get("description") or ""))),
    "screen_click": _screen_click,
    "focus_window": lambda a: focus_window(str(a.get("title") or "")),
    "wait": lambda a: (time.sleep(min(max(float(a.get("seconds") or 1), 0), _MAX_WAIT)),
                       f"Waited {min(max(float(a.get('seconds') or 1), 0), _MAX_WAIT):g} s.")[1],
    "random_data": lambda a: sample_value(str(a.get("type") or "name")),
    "user_data": _user_data,
}
MOUSE_ACTIONS = {"click", "left_click", "double_click", "right_click", "move", "drag", "scroll", "screen_click"}


def computer_control(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    a = dict(parameters or {})
    action = str(a.get("action") or "").strip().lower()
    handler = ACTIONS.get(action)
    if handler is None:
        return f"I don't know the action '{action}'. I can: {', '.join(ACTIONS)}."
    if action in MOUSE_ACTIONS:
        try:
            m = _mouse()
            if not m.is_enabled():
                return m.OFF_MESSAGE
        except ImportError:
            pass
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[computer] {action}")
        except Exception:
            pass
    try:
        return handler(a)
    except ControlError as e:
        return str(e)
    except Exception as e:
        if type(e).__name__ == "MouseControlOff":
            return _mouse().OFF_MESSAGE
        if type(e).__name__ == "FileError":
            return str(e)
        if type(e).__name__ == "FailSafeException":
            return "Stopped: the mouse was moved into a screen corner."
        return f"That didn't work: {str(e)[:200]}"


TOOL = {
    "name": "computer_control",
    "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | drag | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | random_data | user_data"},
            "text": {"type": "STRING", "description": "Text to type or paste"},
            "x": {"type": "INTEGER", "description": "X coordinate"},
            "y": {"type": "INTEGER", "description": "Y coordinate"},
            "x1": {"type": "INTEGER", "description": "Drag start X"},
            "y1": {"type": "INTEGER", "description": "Drag start Y"},
            "x2": {"type": "INTEGER", "description": "Drag end X"},
            "y2": {"type": "INTEGER", "description": "Drag end Y"},
            "keys": {"type": "STRING", "description": "Key combination e.g. 'ctrl+c'"},
            "key": {"type": "STRING", "description": "Single key e.g. 'enter'"},
            "direction": {"type": "STRING", "description": "up | down | left | right"},
            "amount": {"type": "INTEGER", "description": "Scroll amount in wheel notches (default: 3)"},
            "seconds": {"type": "NUMBER", "description": "Seconds to wait (max 30)"},
            "title": {"type": "STRING", "description": "Part of the window title for focus_window"},
            "description": {"type": "STRING", "description": "What to find for screen_find/screen_click, e.g. 'the blue Send button'"},
            "type": {"type": "STRING", "description": "random_data kind: name | email | phone | password | address | city | pincode ..."},
            "field": {"type": "STRING", "description": "Field for user_data: name | email | city ..."},
            "clear_first": {"type": "BOOLEAN", "description": "Clear the field before typing"},
            "path": {"type": "STRING", "description": "Save path for screenshot"},
        },
        "required": ["action"],
    },
    "handler": computer_control,
}
