"""What AURON lived through with the user, kept across sessions.

One small JSON file (companion_state.json, beside chat_history.jsonl) holds:

  last_seen       when the user last said anything
  sessions        how many times AURON has started
  projects        name -> first/last touched, how often, last status/note
  moods           the last few moods the user showed, with the cue
  actions         the last few things AURON did (tool, short summary, ok?)
  open_issues     failures not yet followed by a success: what to bring up
  cooldowns       when each proactive trigger last fired

It is personal data, so it lives with the rest of AURON's memory data and is
git-ignored. Writes are atomic; a damaged file starts fresh instead of
breaking AURON.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

MAX_MOODS = 30
MAX_ACTIONS = 40
MAX_PROJECTS = 25
MAX_ISSUES = 8

STATE_FILENAME = "companion_state.json"


def default_dir() -> Path:
    """Beside the chat history (D:\\AURON_Memory when it exists)."""
    override = os.environ.get("AURON_COMPANION_DIR")
    if override:
        return Path(override)
    try:
        from core.memory.memory_manager import CHAT_HISTORY_DIR
        return Path(CHAT_HISTORY_DIR)
    except Exception:
        return Path(__file__).resolve().parent.parent / "memory"


def _empty() -> dict[str, Any]:
    return {
        "version": 1,
        "last_seen": 0.0,
        "sessions": 0,
        "session_started": 0.0,
        "projects": {},
        "moods": [],
        "actions": [],
        "open_issues": [],
        "cooldowns": {},
    }


class CompanionState:
    """Thread-safe view of companion_state.json. Every method saves at once."""

    def __init__(self, directory: Optional[Path] = None):
        self.path = Path(directory or default_dir()) / STATE_FILENAME
        self._lock = threading.RLock()
        self.data = self._load()

    # ── storage ──────────────────────────────────────────────────────────────

    def _load(self) -> dict[str, Any]:
        data = _empty()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, value in raw.items():
                    if key in data and isinstance(value, type(data[key])):
                        data[key] = value
        except FileNotFoundError:
            pass
        except Exception as exc:
            print(f"[Companion] state unreadable, starting fresh: {exc}")
        return data

    def save(self) -> None:
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.path)
            except Exception as exc:
                print(f"[Companion] could not save state: {exc}")

    # ── sessions & presence ──────────────────────────────────────────────────

    def start_session(self, now: Optional[float] = None) -> float:
        """Count a new session. Returns seconds since the user was last seen (0 = never)."""
        now = now or time.time()
        with self._lock:
            last = float(self.data.get("last_seen") or 0.0)
            self.data["sessions"] = int(self.data.get("sessions") or 0) + 1
            self.data["session_started"] = now
            self.save()
        return (now - last) if last else 0.0

    def touch_seen(self, now: Optional[float] = None) -> None:
        with self._lock:
            self.data["last_seen"] = now or time.time()
            self.save()

    # ── projects ─────────────────────────────────────────────────────────────

    def project_names(self) -> list[str]:
        return list(self.data["projects"])

    def touch_project(self, name: str, status: str = "", note: str = "",
                      now: Optional[float] = None) -> None:
        if not name:
            return
        now = now or time.time()
        with self._lock:
            projects = self.data["projects"]
            entry = projects.get(name) or {"first_seen": now, "mentions": 0}
            entry["last_touched"] = now
            entry["mentions"] = int(entry.get("mentions") or 0) + 1
            if status:
                entry["last_status"] = status
            if note:
                entry["last_note"] = note[:200]
            projects[name] = entry
            if len(projects) > MAX_PROJECTS:
                oldest = sorted(projects, key=lambda n: projects[n].get("last_touched", 0))
                for stale in oldest[: len(projects) - MAX_PROJECTS]:
                    projects.pop(stale, None)
            self.save()

    def active_projects(self, limit: int = 4) -> list[tuple[str, dict]]:
        projects = self.data["projects"]
        ranked = sorted(projects.items(), key=lambda kv: kv[1].get("last_touched", 0), reverse=True)
        return ranked[:limit]

    # ── mood ─────────────────────────────────────────────────────────────────

    def record_mood(self, mood: str, cue: str = "", now: Optional[float] = None) -> None:
        with self._lock:
            moods = self.data["moods"]
            moods.append({"t": now or time.time(), "mood": mood, "cue": cue[:60]})
            del moods[:-MAX_MOODS]
            self.save()

    def recent_mood(self, within_s: float = 3 * 3600, now: Optional[float] = None) -> Optional[dict]:
        now = now or time.time()
        for entry in reversed(self.data["moods"]):
            if now - float(entry.get("t", 0)) <= within_s:
                return entry
            break
        return None

    # ── actions & issues ─────────────────────────────────────────────────────

    def record_action(self, tool: str, summary: str, ok: bool, project: str = "",
                      now: Optional[float] = None) -> None:
        now = now or time.time()
        with self._lock:
            actions = self.data["actions"]
            actions.append({"t": now, "tool": tool, "summary": summary[:160], "ok": ok,
                            "project": project})
            del actions[:-MAX_ACTIONS]
            issues = self.data["open_issues"]
            key = (tool, project)
            # A success for the same tool and project settles the earlier failure.
            issues[:] = [i for i in issues if (i.get("tool"), i.get("project")) != key]
            if not ok:
                issues.append({"t": now, "tool": tool, "project": project, "summary": summary[:200]})
                del issues[:-MAX_ISSUES]
            self.save()

    def recent_actions(self, limit: int = 5) -> list[dict]:
        return list(self.data["actions"][-limit:])

    def open_issues(self) -> list[dict]:
        return list(self.data["open_issues"])

    # ── proactive cooldowns ──────────────────────────────────────────────────

    def ready(self, trigger: str, cooldown_s: float, now: Optional[float] = None) -> bool:
        now = now or time.time()
        last = float(self.data["cooldowns"].get(trigger) or 0.0)
        return now - last >= cooldown_s

    def mark_fired(self, trigger: str, now: Optional[float] = None) -> None:
        with self._lock:
            self.data["cooldowns"][trigger] = now or time.time()
            self.save()
