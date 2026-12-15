"""Self-repair: turn a Python traceback from AURON's own code into a small fix.

Flow for one error:
  1. locate()   find the innermost frame that is AURON source and may be edited
                (the same protected paths as Self Improve: settings, secrets,
                memory, the runtime and the self-improve gate are off limits).
  2. propose()  show the model the code around that line and ask for one
                exact FIND/REPLACE edit, returned as JSON.
  3. The edit becomes a Self Improve Proposal, so it is syntax-checked, and
     when applied it is backed up, logged and undoable exactly like any other
     self-improvement (Data/self_improve/).

Nothing is applied unless the caller asks for it.
"""
from __future__ import annotations

import ast
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from core.self_improve import journal
from core.self_improve.agent import APP_ROOT, Change, PlanError, Proposal, check_path, validate

_CONTEXT_LINES = 40
_FRAME = re.compile(r'File "([^"]+\.py)", line (\d+)(?:, in (\S+))?')
_IGNORED_EXCEPTIONS = {"SystemExit", "KeyboardInterrupt", "GeneratorExit"}

_last_error: str | None = None
_last_error_lock = threading.Lock()


# -- remembering the most recent error ---------------------------------------

def record_error(traceback_text: str) -> None:
    global _last_error
    with _last_error_lock:
        _last_error = traceback_text


def last_error() -> str | None:
    with _last_error_lock:
        return _last_error


# -- step 1: where is the bug? ----------------------------------------------

@dataclass
class Location:
    path: Path             # absolute
    rel: str               # relative to Application/, forward slashes
    line: int
    function: str
    exc_type: str
    exc_message: str


def _exception_line(tb: str) -> tuple[str, str]:
    for line in reversed([l.strip() for l in tb.strip().splitlines() if l.strip()]):
        if line.startswith(("File ", "^", "~")):
            continue
        kind, _, msg = line.partition(":")
        return kind.strip(), msg.strip()
    return "", ""


def locate(traceback_text: str) -> Location | None:
    """The innermost frame inside AURON's editable source, or None."""
    exc_type, exc_message = _exception_line(traceback_text or "")
    root = APP_ROOT.resolve()
    for raw, line, func in reversed(_FRAME.findall(traceback_text or "")):
        path = Path(raw)
        if not path.is_absolute():
            path = APP_ROOT / path
        try:
            path = path.resolve()
            rel = path.relative_to(root).as_posix()
            rel = check_path(rel)
        except (ValueError, OSError, PlanError):
            continue
        if path.is_file():
            return Location(path, rel, int(line), func or "", exc_type, exc_message)
    return None


# -- step 2: ask for an edit -------------------------------------------------

def _excerpt(source: str, line: int) -> str:
    """The enclosing top-level def/class if it is short, else a window of lines."""
    lines = source.splitlines()
    try:
        tree = ast.parse(source)
        for node in ast.walk(tree):
            start, end = getattr(node, "lineno", None), getattr(node, "end_lineno", None)
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and start and end and start <= line <= end and end - start <= 160):
                return "\n".join(lines[start - 1:end])
    except SyntaxError:
        pass
    lo, hi = max(0, line - _CONTEXT_LINES), min(len(lines), line + _CONTEXT_LINES)
    return "\n".join(lines[lo:hi])


_PROMPT = """AURON (a Python desktop assistant) hit this error in {rel}, line {line}:

{exc_type}: {exc_message}

Traceback (most recent call last, trimmed):
{tb}

Code around the failing line:
```python
{code}
```
{notes}
Fix the cause with the smallest change that keeps the code's intent. Reply with
JSON only:
{{"explanation": "<one sentence>",
  "find": "<exact text copied from the code above, enough lines to be unique>",
  "replace": "<the corrected text>"}}"""


def propose(traceback_text: str, notes: str = "") -> dict:
    """{"ok", "message", "proposal", "explanation", "provider", "rel"}."""
    loc = locate(traceback_text)
    if loc is None:
        return {"ok": False, "message": "That error doesn't come from code I'm allowed to edit."}
    if loc.exc_type in _IGNORED_EXCEPTIONS:
        return {"ok": False, "message": "That was a normal shutdown, not a bug."}
    source = loc.path.read_text(encoding="utf-8")
    tb_tail = "\n".join((traceback_text or "").strip().splitlines()[-24:])
    prompt = _PROMPT.format(rel=loc.rel, line=loc.line, exc_type=loc.exc_type,
                            exc_message=loc.exc_message, tb=tb_tail,
                            code=_excerpt(source, loc.line),
                            notes=f"\nExtra context:\n{notes}\n" if notes else "")
    from core.providers import AI
    try:
        reply = AI.generate_json(prompt, max_tokens=1600)
    except Exception as exc:
        return {"ok": False, "message": f"No AI model could write a fix ({exc.__class__.__name__})."}
    provider = getattr(AI, "last_used", "") or ""
    if not isinstance(reply, dict) or not reply.get("find"):
        return {"ok": False, "message": "The model didn't return a usable fix.", "provider": provider}

    find, replace = str(reply["find"]), str(reply.get("replace", ""))
    count = source.count(find)
    if count != 1:
        return {"ok": False, "provider": provider,
                "message": "The suggested fix didn't match the code exactly"
                           + ("" if count == 0 else " (it matched more than one place)") + "."}
    new_source = source.replace(find, replace, 1)
    change = Change(path=loc.rel, old=source, new=new_source)
    problems = validate([change])
    if problems:
        return {"ok": False, "provider": provider, "message": "The fix had errors: " + "; ".join(problems)}
    explanation = str(reply.get("explanation") or f"Fix {loc.exc_type} in {loc.rel}")
    proposal = Proposal(request=f"Repair {loc.exc_type} at {loc.rel}:{loc.line}",
                        summary=explanation, changes=[change], model=provider)
    return {"ok": True, "message": explanation, "proposal": proposal, "explanation": explanation,
            "provider": provider, "rel": loc.rel, "find": find, "replace": replace}


# -- step 3: apply / undo ----------------------------------------------------

def repair(traceback_text: str, notes: str = "", apply: bool = False) -> dict:
    """Propose a fix and, when `apply`, write it through the Self Improve journal.
    Adds "diff" and, when applied, "change_id"."""
    result = propose(traceback_text, notes)
    proposal: Proposal | None = result.get("proposal")
    if not result["ok"] or proposal is None:
        return result
    result["diff"] = proposal.diff
    if apply:
        journal.apply(proposal)
        result["change_id"] = proposal.id
        result["message"] = f"Fixed {result['rel']}: {result['explanation']}"
    return result


def undo(change_id: str | None = None) -> dict:
    try:
        manifest = journal.undo(change_id)
    except LookupError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"Undid {manifest['id']}: {manifest.get('summary', '')}"}


# -- tool --------------------------------------------------------------------

def auto_heal(parameters: dict | str | None = None, player=None, speak=None) -> str:
    args = {"action": parameters} if isinstance(parameters, str) else (parameters or {})
    action = str(args.get("action") or "status").strip().lower()

    if action in ("rollback", "undo", "revert"):
        cid = args.get("patch_id") or args.get("id")
        return undo(None if cid in (None, "", "latest") else str(cid))["message"]

    if action in ("history", "log", "patches", "status"):
        items = [h for h in journal.history(20) if str(h.get("request", "")).startswith("Repair ")]
        if not items:
            return "I haven't repaired any of my own code yet."
        lines = [f"{h['id']} ({h.get('status')}): {h.get('summary', '')}" for h in items[:5]]
        return "Recent self-repairs:\n" + "\n".join(lines)

    if action in ("heal", "fix", "patch", "diagnose"):
        tb = str(args.get("error") or args.get("traceback") or "") or last_error() or ""
        if not tb:
            crash_log = APP_ROOT / "FATAL_CRASH.log"
            if crash_log.is_file():
                tb = crash_log.read_text(encoding="utf-8", errors="replace")
        if not tb:
            return "I don't have a recent error to look at. Paste the traceback and I'll try."
        if speak:
            try:
                speak("Let me look at that error.")
            except Exception:
                pass
        r = repair(tb, notes=str(args.get("notes") or ""), apply=action != "diagnose")
        return r["message"] if r["ok"] or action == "diagnose" else f"I couldn't fix it: {r['message']}"

    return "Choose heal, diagnose, history or rollback."


TOOL = {
    "name": "auto_heal",
    "description": (
        "Repair a bug in AURON's own code from a Python traceback: finds the failing line, asks "
        "the model for a minimal fix, checks it, applies it with a backup, and can undo it. "
        "Use when AURON hits an error in one of its own features."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "heal, diagnose (propose only), history, or rollback"},
            "error": {"type": "STRING", "description": "Optional: the error message or traceback"},
            "patch_id": {"type": "STRING", "description": "Optional: which repair to roll back"},
        },
        "required": ["action"],
    },
}
