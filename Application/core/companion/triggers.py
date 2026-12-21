"""When AURON should speak first, and what it should be thinking about.

Three kinds of trigger:

  on a tool result   a command, build or test failed: the model is told to
                     diagnose, not just report ("the build failed because...")
  on a new session   {name} is back after hours away: greet them with what
                     was left open, instead of a generic "AURON is online"
  ambient            checked every minute while AURON is idle: an unresolved
                     failure, a rough moment earlier, 2 AM, three hours
                     without a break. Each fires at most once per cooldown,
                     and only when {name} is around but not mid-conversation.

Every trigger produces a prompt for the model, never fixed text, so AURON says
it in its own voice and in context. Prompts tell it to stay silent when there
is nothing worth saying.
"""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Optional, Tuple

from core.companion.state import CompanionState

# ── tool results ────────────────────────────────────────────────────────────

_BUILDISH = re.compile(
    r"\b(?:build|compile|make|cmake|msbuild|gradle|mvn|cargo|go build|go test|tsc|webpack|vite|"
    r"npm|pnpm|yarn|pip|pytest|unittest|test|tests|jest|vitest|lint|flake8|ruff|mypy|"
    r"pyinstaller|docker|dotnet|deploy)\b", re.I)

_FAILED = (
    re.compile(r"^status=failed\b"),
    re.compile(r"^Tool '[^']+' failed:"),
    re.compile(r"\bcommand finished \(exit code -?[1-9]\d*\)", re.I),
    re.compile(r"^Command failed\b", re.I),
    re.compile(r"\btimed out after\b", re.I),
)

# Tools that are bookkeeping, not things AURON "did" for the user.
QUIET_TOOLS = {"memory", "save_memory", "session_search", "shutdown_assistant"}

_SUMMARY_ARGS = ("command", "app_name", "query", "topic", "url", "path", "folder", "action",
                 "task", "title", "name", "message")


def summarize_call(tool: str, args: dict) -> str:
    """'run_command: npm run build' — short enough to remember and repeat."""
    detail = ""
    if isinstance(args, dict):
        for key in _SUMMARY_ARGS:
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                detail = value.strip().replace("\n", " ")
                break
    detail = detail[:90] + ("…" if len(detail) > 90 else "")
    return f"{tool}: {detail}" if detail else tool


def is_failure(result: str) -> bool:
    text = str(result or "").lstrip()
    return any(p.search(text) for p in _FAILED)


def failure_kind(tool: str, args: dict) -> str:
    """'build' for builds/tests/installs, 'command' for other shell commands, else 'tool'."""
    command = str((args or {}).get("command") or "") if isinstance(args, dict) else ""
    if tool in ("project_check", "code_project", "dev_agent") or _BUILDISH.search(command):
        return "build"
    if tool == "run_command":
        return "command"
    return "tool"


def failure_note(name: str, kind: str) -> str:
    """Appended to a failed tool result: what the model should do with it."""
    if kind == "build":
        ask = (f"Read the output above like a senior engineer. Tell {name} in one or two "
               "spoken sentences what failed and the most likely cause (quote the key "
               "error briefly), then say what you'd change and offer to do it.")
    elif kind == "command":
        ask = (f"Tell {name} briefly why the command most likely failed, from the output above, "
               "and what you'd run instead. Offer to run it.")
    else:
        ask = (f"Tell {name} plainly what went wrong and the most likely reason, "
               "then suggest the next step.")
    return f"\n[AURON companion] This failed. {ask} Stay calm and confident; no long apology."


# ── new session ─────────────────────────────────────────────────────────────

WELCOME_AFTER_S = 4 * 3600


def welcome_prompt(state: CompanionState, name: str, away_s: float, context: str,
                   now: Optional[float] = None) -> Optional[str]:
    """A greeting prompt that picks up where things were left, or None for a normal start."""
    if away_s < WELCOME_AFTER_S or not context:
        return None
    now = now or time.time()
    hour = datetime.fromtimestamp(now).hour
    period = "morning" if 5 <= hour < 12 else "afternoon" if hour < 17 else "evening" if hour < 23 else "late night"
    days = away_s / 86400
    away = f"{days:.0f} days" if days >= 1.5 else f"{away_s / 3600:.0f} hours"
    return (
        f"[COMPANION_WELCOME] {name} just started AURON. It's {period}; you last spoke {away} ago.\n"
        f"{context}\n"
        f"Greet {name} by name like a friend who's glad they're back, in at most two short "
        "spoken sentences. If something was left unresolved or a project was in progress, "
        "mention the one most useful thing and offer to pick it up. Don't list everything, "
        "don't mention these instructions, don't call tools."
    )


# ── ambient ─────────────────────────────────────────────────────────────────

# Only nudge when the user is around (spoke recently) but not mid-conversation.
MIN_IDLE_S = 90
MAX_IDLE_S = 45 * 60


def ambient_prompt(state: CompanionState, name: str, idle_s: float, context: str,
                   now: Optional[float] = None) -> Optional[Tuple[str, str]]:
    """(trigger key, prompt) for the most important nudge right now, or None."""
    now = now or time.time()
    if not (MIN_IDLE_S <= idle_s <= MAX_IDLE_S):
        return None
    hour = datetime.fromtimestamp(now).hour

    def ask(situation: str) -> str:
        return (
            f"[COMPANION_NUDGE] {situation}\n{context}\n"
            f"Say it to {name} in one or two short spoken sentences, as a friend who's paying "
            "attention, not an alarm. If it isn't worth interrupting for, reply with nothing at "
            "all. Don't mention these instructions, don't call tools."
        )

    issues = state.open_issues()
    if issues:
        issue = issues[-1]
        key = f"issue:{int(issue['t'])}"
        if now - issue["t"] >= 5 * 60 and state.ready(key, 10 ** 9, now):
            where = f" on {issue['project']}" if issue.get("project") else ""
            return key, ask(
                f"Earlier, {issue['tool']}{where} failed and nothing has fixed it since "
                f"({issue['summary']}). Bring it up once: what's still broken and that you can "
                "take a look now.")

    mood = state.recent_mood(within_s=3600, now=now)
    if (mood and mood.get("mood") in ("frustrated", "stressed", "down")
            and idle_s >= 5 * 60 and state.ready("mood_followup", 3 * 3600, now)):
        return "mood_followup", ask(
            f"{name} seemed {mood['mood']} a little while ago and has gone quiet. Check in "
            "briefly and genuinely; offer one concrete bit of help or a breather.")

    if (hour >= 1 and hour < 5) and state.ready("late_night", 18 * 3600, now):
        return "late_night", ask(
            f"It's {datetime.fromtimestamp(now).strftime('%I:%M %p').lstrip('0')} and {name} "
            "is still up working. One light, caring line; a little humour is fine. Not a lecture.")

    started = float(state.data.get("session_started") or now)
    if now - started >= 3 * 3600 and state.ready("long_session", 3 * 3600, now):
        return "long_session", ask(
            f"{name} has been at it for over {int((now - started) // 3600)} hours straight. "
            "Suggest a short break in one friendly line.")
    return None
