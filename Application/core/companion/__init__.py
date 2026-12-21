"""
core/companion — AURON's companion brain.

AURON already knows facts (memory/), the user's profile (user_profile.py) and
how to speak (tts.py). This package is the layer that makes it feel like one
continuous companion instead of a fresh assistant every session:

  persona.py    who AURON is with this person: warm humour, honest pushback,
                confidence, full trust (static, so the system prompt stays
                cache-friendly for local models)
  state.py      what AURON lived through with them: active projects, mood,
                recent actions, unresolved failures, last time they spoke
  mood.py       reads the user's mood from what they say
  projects.py   notices which project the user is working on
  triggers.py   decides when AURON should speak first: a failed build, a
                welcome back, a late night, a long stretch without a break
  voice.py      makes replies sound spoken, and matches delivery to the moment

Everything goes through the single Companion object from get_companion().
"""
from __future__ import annotations

from core.companion.brain import Companion, get_companion

__all__ = ["Companion", "get_companion"]
