"""Fast intents: direct routes for short, unambiguous desktop commands.

Common voice commands such as "volume up" or "play lo-fi on YouTube" need no
reasoning, so they skip the language model and run AURON's existing tools at
once. This keeps them instant even when the answering model is a local one
running on the CPU. Anything that does not match exactly falls through to the
normal tool-enabled chat.
"""
from __future__ import annotations

import re

# Each match yields a list of (tool_name, arguments) steps run in order.
Step = tuple[str, dict]

_MAX_WORDS = 12
_POLITE = re.compile(r"^(?:please\s+|can\s+you\s+|could\s+you\s+)+|\s*(?:please|now)\s*[.!?]*$",
                     re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:don'?t|do not|never|not|without|no)\b")


def _clean(command: str) -> str:
    text = re.sub(r"\s+", " ", command or "").strip().rstrip(".!?")
    return _POLITE.sub("", text).strip()


_ADDRESS = re.compile(r"^\s*(?:hey\s+|ok\s+|okay\s+)?[a-z][\w'-]*\s*[,:]\s+", re.IGNORECASE)
def match(command: str) -> list[Step] | None:
    text = _clean(command)
    if not text:
        return None
    # "AURON, open notepad" - drop a leading name the user addressed AURON by.
    text = _ADDRESS.sub("", text, count=1) if _ADDRESS.match(text) else text
    low = text.lower()

    if len(text.split()) > _MAX_WORDS:
        return None

    m = re.match(r"^play\s+(.+?)\s+on\s+youtube$", low)
    if m:
        query = text[5:5 + len(m.group(1))].strip()
        return [("youtube_video", {"action": "play", "query": query})]

    m = re.match(r"^(?:open|launch|start)\s+notepad\s+and\s+(?:type|write)\s+(.+)$", text,
                 re.IGNORECASE)
    if m:
        return [("open_app", {"app_name": "notepad"}),
                ("computer_settings", {"action": "type_text", "value": m.group(1).strip()})]

    m = re.match(r"^(?:set\s+)?(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?$", low) or \
        re.match(r"^set\s+(?:the\s+)?volume\s+(?:at|to)\s+(\d{1,3})\s*(?:%|percent)?$", low)
    if m:
        return [("computer_settings", {"action": "volume_set",
                                       "value": str(max(0, min(100, int(m.group(1)))))})]
    if re.match(r"^(?:turn\s+(?:the\s+)?volume\s+up|volume\s+up|increase\s+(?:the\s+)?volume|"
                r"raise\s+(?:the\s+)?volume|louder)$", low):
        return [("computer_settings", {"action": "volume_up"})]
    if re.match(r"^(?:turn\s+(?:the\s+)?volume\s+down|volume\s+down|decrease\s+(?:the\s+)?volume|"
                r"lower\s+(?:the\s+)?volume|quieter)$", low):
        return [("computer_settings", {"action": "volume_down"})]
    if re.match(r"^(?:un)?mute(?:\s+(?:the\s+)?(?:volume|sound|audio))?$", low):
        return [("computer_settings", {"action": "toggle_mute"})]

    if re.match(r"^(?:turn\s+(?:the\s+)?brightness\s+up|brightness\s+up|increase\s+(?:the\s+)?brightness|"
                r"raise\s+(?:the\s+)?brightness|brighter)$", low):
        return [("computer_settings", {"action": "brightness_up"})]
    if re.match(r"^(?:turn\s+(?:the\s+)?brightness\s+down|brightness\s+down|decrease\s+(?:the\s+)?brightness|"
                r"lower\s+(?:the\s+)?brightness|dimmer)$", low):
        return [("computer_settings", {"action": "brightness_down"})]

    # Only an explicit request to change the wallpaper. Questions and negations
    # ("tell me about it, don't change my wallpaper") go to the model instead.
    if (re.match(r"^(?:set|change|update|make)\b", low)
            and re.search(r"\b(?:nasa|apod|astronomy)\b", low)
            and re.search(r"\b(?:wallpaper|background)\b", low)
            and not _NEGATION.search(low)):
        return [("nasa_wallpaper", {"action": "set"})]

    return None
