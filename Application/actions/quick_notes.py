"""quick_notes tool: lets the model save, recall and delete the user's "remember this" notes.

Plain phrases ("remember this ...", "what did I ask you to remember?") are caught by
core.quick_notes.match before the model runs; this tool covers everything else, e.g.
"what was that wifi password I gave you?".
"""
from __future__ import annotations

from core import quick_notes


def quick_notes_tool(parameters: dict | None = None, player=None) -> str:
    params = dict(parameters or {})
    if str(params.get("action", "")).lower() == "save":
        params.setdefault("source", "chat")
    return quick_notes.handle(params)


TOOL = {
    "name": "quick_notes",
    "description": (
        "The user's saved notes (things they asked AURON to remember, with the time they said it). "
        "action=save with text when the user says 'remember this/that ...', 'make a note ...' or "
        "'don't let me forget ...'. action=recall (optionally with query) when they ask what they "
        "asked you to remember or what a note said about something. action=delete with query, or "
        "action=delete_last, to remove one. Read the result back as it is."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "save | recall | delete | delete_last"},
            "text": {"type": "STRING", "description": "For save: the note, in the user's words"},
            "query": {"type": "STRING", "description": "For recall/delete: the topic to look for"},
        },
        "required": ["action"],
    },
    "handler": quick_notes_tool,
}
