"""Music for AURON: play a song by name, and control whatever is playing.

Playing a song: if the Spotify app is installed AURON hands it a search, then
starts playback. Without it, AURON finds the song on YouTube and opens it in the
browser. Pause, skip, previous and volume use Windows' media keys, so they work
for any player that is running (Spotify, YouTube in Chrome, VLC...).
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests

_KEYEVENTF_KEYUP = 0x0002
_MEDIA_KEYS = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
}
_VOLUME_STEPS = 6  # each key press is 2% on Windows


def tap(key: str, times: int = 1) -> bool:
    """Press a media key `times` times (Windows), or do the same on macOS."""
    if sys.platform == "darwin":
        from core import mac_support
        return mac_support.media_key(key, times)
    if sys.platform != "win32":
        return False
    vk = _MEDIA_KEYS[key]
    user32 = ctypes.windll.user32
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        if times > 1:
            time.sleep(0.02)
    return True


# -- finding things on this PC -----------------------------------------------

def _first_existing(paths) -> str | None:
    return next((str(p) for p in paths if p and Path(p).is_file()), None)


def spotify_app() -> str | None:
    if sys.platform == "darwin":
        from core import mac_support
        return "Spotify" if mac_support.spotify_installed() else None
    env = os.environ
    return _first_existing([
        Path(env.get("APPDATA", "")) / "Spotify" / "Spotify.exe",
        Path(env.get("LOCALAPPDATA", "")) / "Microsoft" / "WindowsApps" / "Spotify.exe",
        shutil.which("spotify"),
    ])


def _chrome() -> str | None:
    env = os.environ
    return _first_existing([
        Path(env.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(env.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(env.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        shutil.which("chrome"),
    ])


def open_in_browser(url: str) -> None:
    chrome = _chrome()
    if chrome:
        try:
            subprocess.Popen([chrome, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)


# -- playing a named song ----------------------------------------------------

_VIDEO_ID = re.compile(r'"videoId":"([\w-]{11})"')


def youtube_link(song: str) -> str | None:
    """The first regular (non-Shorts) YouTube result for `song`, or None."""
    q = re.sub(r"\b(on\s+)?spotify\b", "", song, flags=re.I).strip()
    try:
        page = requests.get(
            "https://www.youtube.com/results",
            params={"search_query": f"{q} audio", "sp": "EgIQAQ=="},  # videos only
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                     "Accept-Language": "en"},
            timeout=6,
        ).text
    except requests.RequestException:
        return None
    for vid in dict.fromkeys(_VIDEO_ID.findall(page)):
        if f"/shorts/{vid}" not in page:
            return f"https://www.youtube.com/watch?v={vid}"
    return None


def play_song(song: str, player=None) -> str:
    song = song.strip()
    if not song:
        tap("play_pause")
        return "Resumed playback."
    app = spotify_app()
    if app:
        try:
            uri = f"spotify:search:{urllib.parse.quote(song)}"
            if sys.platform == "darwin":
                subprocess.Popen(["open", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.startfile(uri)
            # Spotify needs a moment to show the results before play starts them.
            threading.Timer(1.5, tap, args=("play_pause",)).start()
            return f"Playing '{song}' on Spotify."
        except OSError:
            pass
    link = youtube_link(song)
    if link:
        open_in_browser(link)
        if player is not None and hasattr(player, "write_log"):
            try:
                player.write_log(f"AURON: Playing '{song}' in the browser")
            except Exception:
                pass
        return f"Playing '{song}' in your browser."
    open_in_browser(f"https://open.spotify.com/search/{urllib.parse.quote(song)}")
    return f"I opened Spotify's web player with results for '{song}'."


def open_spotify() -> str:
    app = spotify_app()
    if app:
        cmd = ["open", "-a", app] if sys.platform == "darwin" else [app]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Opened Spotify."
    open_in_browser("https://open.spotify.com")
    return "Opened Spotify's web player."


# -- tool --------------------------------------------------------------------

_KEY_ACTIONS = {
    ("play", "pause", "toggle", "playpause", "resume", "stop"): ("play_pause", 1, "Toggled playback."),
    ("next", "skip", "next_track"): ("next", 1, "Skipped to the next song."),
    ("previous", "prev", "previous_track", "back"): ("previous", 1, "Back to the previous song."),
    ("volume_up", "vol_up", "louder"): ("volume_up", _VOLUME_STEPS, "Turned it up."),
    ("volume_down", "vol_down", "quieter"): ("volume_down", _VOLUME_STEPS, "Turned it down."),
    ("mute", "unmute"): ("mute", 1, "Toggled mute."),
}


def music_control(parameters: dict | None = None, player=None, **_ignored) -> str:
    args = parameters or {}
    action = str(args.get("action") or "search_play").strip().lower()
    query = str(args.get("query") or "").strip()
    for names, (key, times, reply) in _KEY_ACTIONS.items():
        if action in names:
            tap(key, times)
            return reply
    if action in ("open", "open_spotify", "launch"):
        return open_spotify()
    return play_song(query, player=player)


TOOL = {
    "name": "spotify_controller",
    "description": (
        "Play music and control playback. 'search_play' plays a song, artist or album "
        "(Spotify app if installed, otherwise YouTube in the browser). 'play', 'pause', "
        "'next', 'previous', 'volume_up', 'volume_down' and 'mute' control whatever is "
        "playing. 'open_spotify' opens Spotify."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "search_play, play, pause, next, previous, volume_up, volume_down, mute, open_spotify",
            },
            "query": {"type": "STRING", "description": "Song, artist or album to play, for search_play"},
        },
        "required": ["action"],
    },
}
