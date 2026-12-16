"""Send a chat message through WhatsApp, Telegram, Signal, Discord, Instagram
or Messenger, the way a person would with the keyboard.

AURON always shows the message and asks before this runs (core/main.py).

* A phone number on WhatsApp opens the chat directly with the text filled
  in (whatsapp:// in the app, or WhatsApp Web), so no contact search is
  needed. A Telegram @username opens with tg://resolve.
* Otherwise AURON opens the app, focuses it, searches for the contact with
  Ctrl+F, opens the first match and pastes the message.
* Instagram and Messenger use their websites.

Text is pasted rather than typed, so any language works.
"""
from __future__ import annotations

import re
import time
import urllib.parse
import webbrowser

from actions.computer_control import ControlError, _keys, focus_window, paste_text
from actions.open_app import find_app, launch

APPS = {
    "whatsapp": ("WhatsApp", {"whatsapp", "wa", "wapp", "wp"}),
    "telegram": ("Telegram", {"telegram", "tg"}),
    "signal": ("Signal", {"signal"}),
    "discord": ("Discord", {"discord"}),
    "instagram": ("Instagram", {"instagram", "insta", "ig"}),
    "messenger": ("Messenger", {"messenger", "facebook", "fb"}),
}
_PHONE = re.compile(r"^\+?[\d\s\-()]{8,}$")


def platform_key(text: str) -> str:
    t = (text or "whatsapp").strip().lower()
    for key, (_name, words) in APPS.items():
        if t in words or any(w in t for w in words if len(w) > 3):
            return key
    return t


def _wait_for_window(title: str, seconds: float = 12) -> None:
    end = time.monotonic() + seconds
    while True:
        try:
            focus_window(title)
            time.sleep(0.6)
            return
        except ControlError:
            if time.monotonic() > end:
                raise ControlError(f"{title} didn't open.")
            time.sleep(0.5)


def _press(*keys: str, pause: float = 0.3) -> None:
    k = _keys()
    (k.hotkey(*keys) if len(keys) > 1 else k.press(keys[0]))
    time.sleep(pause)


def _whatsapp_number(number: str, text: str) -> str:
    digits = re.sub(r"\D", "", number)
    if len(digits) == 10:                       # an Indian mobile number without the code
        digits = "91" + digits
    query = urllib.parse.urlencode({"phone": digits, "text": text})
    if find_app("whatsapp"):
        webbrowser.open(f"whatsapp://send?{query}")
        _wait_for_window("WhatsApp")
        time.sleep(1.5)
    else:
        webbrowser.open(f"https://web.whatsapp.com/send?{query}")
        time.sleep(12)                          # WhatsApp Web loads the chat slowly
    _press("enter")
    return f"Sent to {number} on WhatsApp."


def _desktop_app(key: str, receiver: str, text: str) -> str:
    name = APPS.get(key, (key.title(), set()))[0]
    if not find_app(key):
        raise ControlError(f"{name} isn't installed on this PC.")
    if key == "telegram" and receiver.startswith("@"):
        webbrowser.open(f"tg://resolve?domain={receiver[1:]}")
        _wait_for_window("Telegram")
    else:
        launch(name)
        _wait_for_window(name)
        _press("ctrl", "f", pause=0.5)
        _press("ctrl", "a", pause=0.1)
        paste_text(receiver)
        time.sleep(1.5)                         # search results appear as you type
        if key == "discord":                    # Discord's quick switcher needs the first result picked
            _press("down", pause=0.2)
        _press("enter", pause=1.0)
    paste_text(text)
    time.sleep(0.2)
    _press("enter")
    return f"Sent to {receiver} on {name}."


def _website(key: str, receiver: str, text: str) -> str:
    if key == "instagram":
        webbrowser.open("https://www.instagram.com/direct/new/")
        time.sleep(6)
        paste_text(receiver)
        time.sleep(2)
        _press("down", pause=0.2)
        _press("enter", pause=0.5)
        for _ in range(4):                      # move focus to the Chat button
            _press("tab", pause=0.15)
        _press("enter", pause=3)
    else:
        webbrowser.open("https://www.messenger.com/")
        time.sleep(6)
        _press("ctrl", "f", pause=0.5)
        paste_text(receiver)
        time.sleep(1.5)
        _press("down", pause=0.2)
        _press("enter", pause=1.5)
    paste_text(text)
    _press("enter")
    return f"Sent to {receiver} on {APPS[key][0]}."


def send_message(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    a = parameters or {}
    receiver = str(a.get("receiver") or "").strip()
    text = str(a.get("message_text") or "").strip()
    key = platform_key(str(a.get("platform") or "whatsapp"))
    if not receiver:
        return "Who should I send it to?"
    if not text:
        return "What should the message say?"
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[message] {key} -> {receiver}")
        except Exception:
            pass
    try:
        if key == "whatsapp" and _PHONE.match(receiver):
            return _whatsapp_number(receiver, text)
        if key in ("instagram", "messenger"):
            return _website(key, receiver, text)
        return _desktop_app(key, receiver, text)
    except ControlError as e:
        return f"I didn't send it: {e}"
    except Exception as e:
        return f"I didn't send it: {str(e)[:200]}"


TOOL = {
    "name": "send_message",
    "description": "Sends a text message via WhatsApp, Telegram, or other messaging platform.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "receiver": {"type": "STRING", "description": "Contact name, phone number (WhatsApp) or @username (Telegram)"},
            "message_text": {"type": "STRING", "description": "The message to send"},
            "platform": {"type": "STRING", "description": "Platform: WhatsApp, Telegram, Signal, Discord, Instagram, Messenger"},
        },
        "required": ["receiver", "message_text", "platform"],
    },
    "handler": send_message,
}
