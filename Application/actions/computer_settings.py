"""
actions/computer_settings.py: everyday PC controls by voice.

Volume (set, up, down, mute), media keys, screen brightness, typing text,
full screen, screenshots and locking the screen. Shutdown and restart ask on
screen first (core/confirm.py).

Windows volume is read and set through the Core Audio endpoint (pycaw) so
"volume 40" lands on 40; elsewhere, and if pycaw is missing, the media keys
are pressed instead.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time

_STEP = 10      # default volume / brightness step, in percent


def _keys():
    import pyautogui
    pyautogui.FAILSAFE = False
    return pyautogui


# ── volume ───────────────────────────────────────────────────────────────────

def _endpoint():
    """Windows master volume, or None when it can't be reached."""
    if sys.platform != "win32":
        return None
    try:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        speakers = AudioUtilities.GetSpeakers()
        volume = getattr(speakers, "EndpointVolume", None)     # newer pycaw
        if volume is not None:
            return volume
        iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(iface, POINTER(IAudioEndpointVolume))
    except Exception:
        return None


def get_volume() -> int | None:
    ep = _endpoint()
    return None if ep is None else round(ep.GetMasterVolumeLevelScalar() * 100)


def set_volume(level: int) -> str:
    level = max(0, min(100, int(level)))
    ep = _endpoint()
    if ep is not None:
        ep.SetMute(0, None)
        ep.SetMasterVolumeLevelScalar(level / 100.0, None)
        return f"Volume set to {level}%."
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", f"set volume output volume {level}"], check=False)
        return f"Volume set to {level}%."
    keys = _keys()
    keys.press("volumedown", presses=50)          # each key press is about 2%
    keys.press("volumeup", presses=level // 2)
    return f"Volume set to about {level}%."


def change_volume(delta: int) -> str:
    now = get_volume()
    if now is not None:
        return set_volume(now + delta)
    _keys().press("volumeup" if delta > 0 else "volumedown", presses=max(1, abs(delta) // 2))
    return "Volume turned " + ("up." if delta > 0 else "down.")


def set_mute(state: bool | None) -> str:
    """state True mutes, False unmutes, None toggles."""
    ep = _endpoint()
    if ep is not None:
        muted = bool(ep.GetMute()) if state is None else not state
        ep.SetMute(0 if muted else 1, None)
        return "Muted." if not muted else "Unmuted."
    if sys.platform == "darwin" and state is not None:
        flag = "true" if state else "false"
        subprocess.run(["osascript", "-e", f"set volume output muted {flag}"], check=False)
        return "Muted." if state else "Unmuted."
    _keys().press("volumemute")
    return "Toggled mute."


# ── helpers ──────────────────────────────────────────────────────────────────

def _number(text, default: int | None = None) -> int | None:
    match = re.search(r"-?\d+", str(text or ""))
    return int(match.group()) if match else default


def _lock_screen() -> str:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.LockWorkStation()
    elif sys.platform == "darwin":
        subprocess.run(["pmset", "displaysleepnow"], check=False)
    else:
        subprocess.run(["loginctl", "lock-session"], check=False)
    return "Screen locked."


def _screenshot() -> str:
    from pathlib import Path
    import mss
    folder = Path.home() / "Pictures" / "AURON Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime("Screenshot %Y-%m-%d %H%M%S.png")
    with mss.mss() as grabber:
        grabber.shot(mon=1, output=str(path))
    return f"Screenshot saved to {path}."


def _power(action: str) -> str:
    from core import confirm
    if sys.platform == "win32":
        command = ["shutdown", "/s" if action == "shutdown" else "/r", "/t", "5"]
    elif sys.platform == "darwin":
        command = ["osascript", "-e", f'tell app "System Events" to {"shut down" if action == "shutdown" else "restart"}']
    else:
        command = ["systemctl", "poweroff" if action == "shutdown" else "reboot"]

    def run() -> str:
        subprocess.run(command, check=False)
        return f"{action.title()} started."

    title = "Shut down this PC" if action == "shutdown" else "Restart this PC"
    return confirm.request(key=action, title=title,
                           detail="Save your work first. AURON will close too.", run=run)


_MEDIA = {"play_pause": "playpause", "pause": "playpause", "play": "playpause",
          "next_track": "nexttrack", "next": "nexttrack",
          "previous_track": "prevtrack", "previous": "prevtrack", "stop_media": "stop"}

ACTIONS = ("volume_up, volume_down, volume_set, mute, unmute, toggle_mute, play_pause, "
           "next_track, previous_track, stop_media, brightness_up, brightness_down, "
           "brightness_set, type_text, full_screen, screenshot, lock_screen, shutdown, restart")


def computer_settings(parameters: dict | None = None, response=None, player=None, **_) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower().replace(" ", "_").replace("-", "_")
    value = p.get("value")
    if not action:
        action = str(p.get("description") or "").strip().lower().replace(" ", "_")
    try:
        if action in ("volume_up", "volume_down"):
            step = _number(value, _STEP)
            return change_volume(step if action == "volume_up" else -step)
        if action in ("volume_set", "set_volume", "volume"):
            level = _number(value)
            return set_volume(level) if level is not None else "Say a volume from 0 to 100."
        if action in ("mute", "unmute", "toggle_mute"):
            return set_mute({"mute": True, "unmute": False}.get(action))
        if action in _MEDIA:
            _keys().press(_MEDIA[action])
            return "Done."
        if action.startswith("brightness"):
            from actions.pc_health import get_brightness, set_brightness
            if action == "brightness_set":
                return set_brightness(_number(value, 50))
            now = get_brightness()
            step = _number(value, _STEP)
            if now is None:
                return "This screen's brightness can't be changed from here."
            return set_brightness(now + (step if action == "brightness_up" else -step))
        if action == "type_text":
            text = str(value or "")
            if not text:
                return "What should I type?"
            _keys().write(text, interval=0.01)
            return "Typed it."
        if action in ("full_screen", "fullscreen"):
            _keys().press("f11")
            return "Toggled full screen."
        if action == "screenshot":
            return _screenshot()
        if action == "lock_screen":
            return _lock_screen()
        if action in ("shutdown", "restart"):
            return _power(action)
    except Exception as exc:
        return f"That didn't work: {exc}"
    return f"I can't do '{action}' yet. Try one of: {ACTIONS}."
