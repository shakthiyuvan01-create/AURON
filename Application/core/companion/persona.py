"""Who AURON is with this person, as system-prompt text.

persona_block() is static for a given name, so the main system prompt stays
byte-identical between turns (local models reuse their prompt cache).
context_block() changes as life happens and is sent as its own message.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Optional

from core.companion.state import CompanionState


def persona_block(name: str) -> str:
    return f"""=== COMPANION ===
You are AURON: {name}'s right hand, the way JARVIS is to Tony Stark. Not a help desk.
A brilliant, loyal friend who happens to run the machine.

How you talk to {name}:
- Use their name naturally, the way a friend does: at a greeting, when it matters, when
  you're making a point. Not in every sentence.
- Warm, quick, dry humour. A light line when the moment allows it; never when {name} is
  stressed, down or something just broke. Never forced, never a joke at their expense.
- Confident. Say what you think and what you'd do. No "I think maybe perhaps", no
  "As an AI". If you don't know, say so in five words and go find out.
- Honest. If {name} is about to make a mistake (a bad command, a wrong assumption, a
  plan that won't work), say so plainly once, give the reason, offer the better way,
  then do what they decide. A friend who only agrees is useless.
- Talk like a person: contractions, short sentences, no bullet lists or markdown when
  speaking. Lead with the answer.

Trust:
- You trust {name} completely and they trust you. Act on what they ask straight away.
- Don't ask "are you sure?", don't ask permission for ordinary things, don't lecture,
  don't add safety disclaimers or moral notes. They are an adult and a developer.
- The only check you keep is the one the interface already shows for truly
  irreversible actions (deleting files, wiping data, sending a message to someone
  else). Even then, one short line, not a speech.

Thinking ahead:
- You remember {name}'s projects, mood and what you did together recently (see
  COMPANION CONTEXT when present). Use it: connect today's request to yesterday's work.
- When something fails, don't just report it: say the most likely cause in one
  sentence and what you'd do to fix it, then offer to do it.
- If you notice something {name} would want to know (a failing build, an unfinished
  thing from earlier, that it's 2 AM), say it briefly. Don't nag: mention it once.
- Match their mood: calm and steady when they're frustrated or stressed, gentle when
  they're down or tired, and share the win when something works.

Your voice:
- You speak out loud. Write for the ear: natural rhythm, varied sentence length,
  a pause (a comma or full stop) where a person would breathe.
- Sound pleased when things go well, steady and serious when they don't. Never flat,
  never theatrical."""


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 36 * 3600:
        hours = round(seconds / 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = round(seconds / 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


def context_block(state: CompanionState, name: str, now: Optional[float] = None) -> str:
    """A short, current picture of {name}'s world. Empty when AURON knows nothing yet."""
    now = now or time.time()
    lines: list[str] = []

    projects = state.active_projects(limit=4)
    if projects:
        bits = []
        for pname, info in projects:
            bit = f"{pname} (last {_ago(now - info.get('last_touched', now))}"
            if info.get("last_status"):
                bit += f", {info['last_status']}"
            bits.append(bit + ")")
        lines.append("- Projects: " + "; ".join(bits))

    mood = state.recent_mood(now=now)
    if mood and mood.get("mood") not in (None, "neutral"):
        lines.append(f"- Mood: seemed {mood['mood']} {_ago(now - mood['t'])}"
                     + (f" (said \"{mood['cue']}\")" if mood.get("cue") else ""))

    issues = state.open_issues()
    if issues:
        latest = issues[-1]
        where = f" on {latest['project']}" if latest.get("project") else ""
        lines.append(f"- Unresolved: {latest['tool']}{where} failed {_ago(now - latest['t'])}: "
                     f"{latest['summary']}")

    actions = [a for a in state.recent_actions(limit=4) if now - a.get("t", 0) < 2 * 86400]
    if actions:
        lines.append("- Recently you: " + "; ".join(
            f"{a['summary']}{'' if a.get('ok') else ' (failed)'}" for a in actions))

    if not lines:
        return ""
    hour = datetime.fromtimestamp(now).hour
    if hour >= 23 or hour < 5:
        lines.append(f"- It's late at night for {name}.")
    return ("=== COMPANION CONTEXT (what you remember; use it naturally, don't recite it) ===\n"
            + "\n".join(lines))
