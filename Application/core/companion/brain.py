"""The Companion: one object the rest of AURON talks to.

    from core.companion import get_companion
    companion = get_companion()

    companion.system_block()              static persona text for the system prompt
    companion.context_message()           what AURON remembers right now
    companion.observe_user(text)          every thing the user says
    companion.observe_tool(n, args, res)  every tool result; returns a note to append
    companion.start_session()             at startup; a welcome-back prompt or None
    companion.next_nudge(idle_s)          once a minute; a proactive prompt or None
    companion.delivery(reply)             (tone, speed factor, Gemini style line)

Every method swallows its own errors: the companion layer must never be the
reason AURON fails to answer.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional, Tuple

from core.companion import mood as _mood
from core.companion import persona as _persona
from core.companion import projects as _projects
from core.companion import triggers as _triggers
from core.companion import voice as _voice
from core.companion.state import CompanionState


def _address_name() -> str:
    try:
        from core.user_profile import address_name
        return address_name()
    except Exception:
        return "Friend"


class Companion:
    def __init__(self, directory: Optional[Path] = None, name: Optional[str] = None):
        self.state = CompanionState(directory)
        self._name = name

    @property
    def name(self) -> str:
        return self._name or _address_name()

    # ── prompt text ──────────────────────────────────────────────────────────

    def system_block(self) -> str:
        return _persona.persona_block(self.name)

    def context_message(self, now: Optional[float] = None) -> str:
        try:
            return _persona.context_block(self.state, self.name, now=now)
        except Exception as exc:
            print(f"[Companion] context skipped: {exc}")
            return ""

    # ── observing ────────────────────────────────────────────────────────────

    def observe_user(self, text: str, now: Optional[float] = None) -> None:
        try:
            if not text or text.startswith("["):      # internal prompts, not the user
                return
            self.state.touch_seen(now)
            found = _mood.detect_mood(text)
            if found:
                self.state.record_mood(found[0], found[1], now=now)
            project = _projects.from_text(text, self.state.project_names())
            if project:
                self.state.touch_project(project, note=text[:120], now=now)
        except Exception as exc:
            print(f"[Companion] observe_user skipped: {exc}")

    def observe_tool(self, tool: str, args: dict, result: str,
                     now: Optional[float] = None) -> str:
        """Record what AURON did. Returns text to append to the tool result ('' if none)."""
        try:
            if tool in _triggers.QUIET_TOOLS:
                return ""
            args = args if isinstance(args, dict) else {}
            failed = _triggers.is_failure(result)
            summary = _triggers.summarize_call(tool, args)
            project = _projects.from_tool_args(args) or ""
            self.state.record_action(tool, summary, ok=not failed, project=project, now=now)
            if project:
                kind = _triggers.failure_kind(tool, args)
                status = ""
                if kind == "build":
                    status = "build failing" if failed else "build passing"
                self.state.touch_project(project, status=status, now=now)
            if failed:
                return _triggers.failure_note(self.name, _triggers.failure_kind(tool, args))
        except Exception as exc:
            print(f"[Companion] observe_tool skipped: {exc}")
        return ""

    def observe_background_failure(self, title: str, error: str) -> None:
        try:
            self.state.record_action("background_task", f"background task: {title}"[:160],
                                     ok=False)
        except Exception as exc:
            print(f"[Companion] background failure not recorded: {exc}")

    # ── proactive ────────────────────────────────────────────────────────────

    def start_session(self, now: Optional[float] = None) -> Optional[str]:
        try:
            away = self.state.start_session(now)
            return _triggers.welcome_prompt(self.state, self.name, away,
                                            self.context_message(now), now=now)
        except Exception as exc:
            print(f"[Companion] start_session skipped: {exc}")
            return None

    def next_nudge(self, idle_s: float, now: Optional[float] = None) -> Optional[str]:
        try:
            now = now or time.time()
            found = _triggers.ambient_prompt(self.state, self.name, idle_s,
                                             self.context_message(now), now=now)
            if not found:
                return None
            key, prompt = found
            self.state.mark_fired(key, now)
            return prompt
        except Exception as exc:
            print(f"[Companion] nudge skipped: {exc}")
            return None

    # ── voice ────────────────────────────────────────────────────────────────

    def speakable(self, text: str) -> str:
        try:
            return _voice.speakable(text)
        except Exception:
            return text

    def delivery(self, reply: str) -> Tuple[str, float, str]:
        try:
            recent = self.state.recent_mood(within_s=1800)
            tone = _voice.tone_of(reply, recent.get("mood") if recent else None)
            return tone, _voice.speed_factor(tone), _voice.gemini_delivery(tone)
        except Exception:
            return "neutral", 1.0, ""


_instance: Optional[Companion] = None
_instance_lock = threading.Lock()


def get_companion() -> Companion:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = Companion()
        return _instance
