"""Self-repair for AURON: a traceback becomes a small, reviewable code fix.

This builds on core/self_repair.py and the Self Improve journal, but adds the
parts that turn "it crashed" into a patch the panel can show and apply:

  * locate_frame(tb)       pick the innermost frame inside AURON's editable
                           source, skipping site-packages and the Python
                           standard library; resolves bare filenames by
                           searching the usual subfolders.
  * ast_context(src, line) return the deepest enclosing def/class around the
                           failing line (not just the top-level function), plus
                           the module's import lines - the model needs both to
                           write a correct fix.
  * resilient_replace(...) apply a find/replace with three fallbacks: exact,
                           line-ending normalised, and an indentation-insensitive
                           sliding match in a window around the line. Keeps the
                           file compilable when the model's copy drifted a few
                           spaces.
  * propose(tb)            ask the provider for one surgical edit, validate it,
                           build a Proposal that the panel can show as a diff.
  * apply(proposal)        write it through the journal (same backup, log and
                           undo as any other self-improvement) and run
                           py_compile on the result; if the compile fails,
                           roll the change back and report why.

Nothing is written unless the caller asks for it. Protected files (secrets,
settings, the self-improve gate itself, Data/, Runtime/, memory/) are off
limits here too, through check_path from core.self_improve.agent.
"""
from __future__ import annotations

import ast
import json
import py_compile
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .agent import APP_ROOT, Change, PlanError, Proposal, check_path, is_blocked, validate
from . import journal

# Frames from these locations are not AURON code we would patch.
_THIRD_PARTY_MARKERS = ("site-packages", ".venv", "/lib/python", "\\lib\\python",
                        "\\python3", "/python3", "frozen importlib")
_IGNORED_EXCEPTIONS = {"SystemExit", "KeyboardInterrupt", "GeneratorExit"}
_FRAME_RE = re.compile(r'File "([^"]+\.py)", line (\d+)(?:, in (\S+))?')
_SEARCH_DIRS = ("actions", "actions/ingested", "core", "core/tasks",
                "core/providers", "agents", "dashboard", "tools")

_last_error: str | None = None
_last_error_lock = threading.Lock()


# ─── remembering the most recent error ──────────────────────────────────────

def record_error(traceback_text: str) -> None:
    """Keep the newest traceback so the panel can heal it later."""
    global _last_error
    with _last_error_lock:
        _last_error = traceback_text


def last_error() -> str | None:
    with _last_error_lock:
        return _last_error


# ─── step 1: find the failing frame ─────────────────────────────────────────

@dataclass
class Frame:
    path: Path                # absolute, inside APP_ROOT
    rel: str                  # relative to Application/, forward slashes
    line: int
    function: str
    exc_type: str
    exc_message: str


def _exception_line(tb: str) -> tuple[str, str]:
    """Pull `ExceptionType: message` out of the last non-frame line."""
    for raw in reversed([l.strip() for l in (tb or "").strip().splitlines() if l.strip()]):
        if raw.startswith(("File ", "^", "~", "Traceback")):
            continue
        kind, _, msg = raw.partition(":")
        return kind.strip(), msg.strip()
    return "", ""


def _resolve(raw: str) -> Path | None:
    """Turn a traceback path into the real file under APP_ROOT, if it lives there."""
    low = raw.lower()
    if any(m in low for m in _THIRD_PARTY_MARKERS):
        return None
    p = Path(raw)
    root = APP_ROOT.resolve()
    if p.is_absolute() and p.is_file():
        try:
            p.resolve().relative_to(root)
            return p.resolve()
        except ValueError:
            return None
    candidate = (APP_ROOT / p).resolve() if not p.is_absolute() else p
    if candidate.is_file():
        try:
            candidate.relative_to(root)
            return candidate
        except ValueError:
            return None
    # Bare filename: search the usual folders.
    for sub in _SEARCH_DIRS:
        guess = (APP_ROOT / sub / p.name)
        if guess.is_file():
            return guess.resolve()
    return None


def locate_frame(traceback_text: str) -> Frame | None:
    """The innermost frame in AURON source that we are allowed to edit."""
    exc_type, exc_message = _exception_line(traceback_text or "")
    if exc_type in _IGNORED_EXCEPTIONS:
        return None
    root = APP_ROOT.resolve()
    for raw, line, func in reversed(_FRAME_RE.findall(traceback_text or "")):
        resolved = _resolve(raw)
        if resolved is None:
            continue
        try:
            rel = resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        if is_blocked(rel):
            continue
        try:
            rel = check_path(rel)
        except PlanError:
            continue
        return Frame(resolved, rel, int(line), (func or "").strip(),
                     exc_type, exc_message)
    return None


# ─── step 2: build the context we send to the model ─────────────────────────

def ast_context(source: str, line: int, window: int = 35) -> tuple[str, str]:
    """Return (snippet, enclosing_name).

    The snippet is the module's top-of-file imports plus the smallest enclosing
    function, method or class body that still contains `line`. When the AST
    cannot be parsed we fall back to a ±`window`-line window around the line.
    """
    lines = source.splitlines(keepends=True)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        lo, hi = max(0, line - window), min(len(lines), line + window)
        return "".join(lines[lo:hi]), ""

    # Imports stay together at the top of the snippet.
    imports: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            start = getattr(node, "lineno", 1) - 1
            end = getattr(node, "end_lineno", start + 1)
            imports.extend(lines[start:end])

    # Deepest enclosing def/class.
    target: ast.AST | None = None
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        start = getattr(node, "lineno", 0)
        end = getattr(node, "end_lineno", 0)
        if not (start and end and start <= line <= end):
            continue
        if target is None:
            target = node
            continue
        t_span = getattr(target, "end_lineno", 0) - getattr(target, "lineno", 0)
        if (end - start) < t_span:
            target = node

    if target is None:
        lo, hi = max(0, line - window), min(len(lines), line + window)
        return "".join(imports[:25]) + "\n" + "".join(lines[lo:hi]), ""

    start = max(0, getattr(target, "lineno", 1) - 1)
    end = min(len(lines), getattr(target, "end_lineno", len(lines)))
    name = getattr(target, "name", "")
    body = "".join(lines[start:end])
    header = "".join(imports[:25])
    marker = f"# [context around line {line}" + (f" in {name}" if name else "") + "]\n"
    snippet = (header + "\n" if header else "") + marker + body
    return snippet, name


# ─── step 3: resilient find-and-replace ─────────────────────────────────────

def resilient_replace(source: str, find: str, replace: str,
                      near_line: int | None = None) -> tuple[str, str]:
    """Apply `find`→`replace` with three fallbacks.

    Returns (new_source, how) where `how` describes the match path taken:
    "exact", "normalised", or "indent". Raises PlanError when nothing matches,
    or when the exact text appears more than once (ambiguous).
    """
    if find and find in source:
        if source.count(find) > 1:
            raise PlanError("The text to replace appears more than once; narrow it.")
        return source.replace(find, replace, 1), "exact"

    # Normalise line endings and try again.
    s_norm = source.replace("\r\n", "\n")
    f_norm = find.replace("\r\n", "\n")
    r_norm = replace.replace("\r\n", "\n")
    if f_norm and f_norm in s_norm:
        if s_norm.count(f_norm) > 1:
            raise PlanError("The text to replace appears more than once; narrow it.")
        return s_norm.replace(f_norm, r_norm, 1), "normalised"

    # Indentation-insensitive sliding match in a window around the line.
    src_lines = s_norm.split("\n")
    find_lines = [l.strip() for l in f_norm.split("\n") if l.strip()]
    if not find_lines:
        raise PlanError("The fix has no text to find.")
    lo = max(0, (near_line or 1) - 60)
    hi = min(len(src_lines), (near_line or len(src_lines)) + 60)
    for i in range(lo, hi):
        s_idx, t_idx = i, 0
        while s_idx < len(src_lines) and t_idx < len(find_lines):
            s_line = src_lines[s_idx].strip()
            if not s_line:                       # tolerate blank lines
                s_idx += 1
                continue
            if s_line != find_lines[t_idx]:
                break
            s_idx += 1
            t_idx += 1
        if t_idx == len(find_lines):
            # Preserve the leading indent of the first matched line.
            indent = src_lines[i][:len(src_lines[i]) - len(src_lines[i].lstrip())]
            rep_lines = [indent + l if l else "" for l in r_norm.split("\n")]
            new = src_lines[:i] + rep_lines + src_lines[s_idx:]
            return "\n".join(new), "indent"
    raise PlanError("Could not find the text to replace in the source file.")


# ─── step 4: ask the model for an edit ──────────────────────────────────────

_PROMPT = """AURON (a Python 3.12 desktop assistant) hit this error in {rel}, line {line}.

{exc_type}: {exc_message}

Traceback (trimmed, most recent call last):
{tb}

Code around the failing line:
```python
{code}
```
{notes}
Fix the real cause with the smallest change that keeps the code's intent. Do
not reshape the module, do not add new imports unless strictly needed. The
`find` text must appear verbatim in the code above (enough lines to be unique).

Reply with JSON only:
{{"explanation": "<one plain sentence for the user>",
  "find": "<exact text copied from the code above>",
  "replace": "<the corrected text>"}}"""


def _ask_model(prompt: str) -> tuple[dict, str]:
    from core.providers import AI
    try:
        reply = AI.generate_json(prompt, max_tokens=1600,
                                 system="You repair small Python bugs with surgical edits.")
    except Exception as exc:
        raise PlanError(f"no provider wrote a fix ({exc.__class__.__name__})") from exc
    provider = getattr(AI, "last_used", "") or ""
    if not isinstance(reply, dict):
        # Some providers return the JSON string still wrapped in text.
        try:
            reply = json.loads(str(reply))
        except (TypeError, ValueError):
            raise PlanError("the model did not return JSON")
    if not reply.get("find"):
        raise PlanError("the model did not return a usable fix")
    return reply, provider


# ─── step 5: proposal and apply ─────────────────────────────────────────────

def propose(traceback_text: str, notes: str = "") -> Proposal:
    """Build a Self Improve Proposal from a traceback. Raises PlanError."""
    frame = locate_frame(traceback_text)
    if frame is None:
        raise PlanError("that error does not point at code I am allowed to edit")

    source = frame.path.read_text(encoding="utf-8")
    snippet, scope = ast_context(source, frame.line)
    tb_tail = "\n".join((traceback_text or "").strip().splitlines()[-28:])
    prompt = _PROMPT.format(
        rel=frame.rel, line=frame.line,
        exc_type=frame.exc_type or "Error",
        exc_message=frame.exc_message or "",
        tb=tb_tail, code=snippet,
        notes=f"\nExtra context: {notes}\n" if notes else "",
    )
    reply, provider = _ask_model(prompt)

    find = str(reply["find"])
    replace = str(reply.get("replace", ""))
    new_source, how = resilient_replace(source, find, replace, near_line=frame.line)

    change = Change(path=frame.rel, old=source, new=new_source)
    problems = validate([change])
    if problems:
        raise PlanError("the fix had errors: " + "; ".join(problems))

    scope_note = f" in {scope}" if scope else ""
    explanation = str(reply.get("explanation") or
                      f"Repair {frame.exc_type} at {frame.rel}:{frame.line}{scope_note}")
    summary = explanation + (f"  (matched by {how})" if how != "exact" else "")
    return Proposal(
        request=f"Repair {frame.exc_type or 'error'} at {frame.rel}:{frame.line}",
        summary=summary, changes=[change], model=provider,
    )


def apply(proposal: Proposal) -> dict:
    """Write the proposal through the journal and verify the file still compiles.
    Returns {"ok", "change_id", "message"}. On a post-write compile failure the
    change is undone and the error is reported.
    """
    folder = journal.apply(proposal)
    # Post-write compile: catches bugs an AST-only parse misses, such as a
    # NameError in a decorator evaluated at import.
    for c in proposal.changes:
        if not c.path.endswith(".py"):
            continue
        target = APP_ROOT / c.path
        try:
            py_compile.compile(str(target), doraise=True)
        except py_compile.PyCompileError as exc:
            journal.undo(proposal.id)
            return {"ok": False, "change_id": proposal.id,
                    "message": f"compile check failed after writing {c.path}: {exc.msg.strip()}"
                               f". Undone."}
    return {"ok": True, "change_id": proposal.id,
            "message": f"Repair {proposal.id} applied and verified.",
            "folder": str(folder)}


def heal(traceback_text: str | None = None, notes: str = "",
         apply_change: bool = True) -> dict:
    """Convenience front door: propose a fix and, by default, apply it.
    Returns {"ok", "message", "proposal"?, "change_id"?}.
    """
    tb = traceback_text or last_error()
    if not tb:
        crash = APP_ROOT / "FATAL_CRASH.log"
        if crash.is_file():
            tb = crash.read_text(encoding="utf-8", errors="replace")
    if not tb:
        return {"ok": False, "message": "No recent error to work on. Paste the traceback."}
    try:
        proposal = propose(tb, notes=notes)
    except PlanError as exc:
        return {"ok": False, "message": str(exc)}
    if not apply_change:
        return {"ok": True, "proposal": proposal, "message": proposal.summary}
    result = apply(proposal)
    result["proposal"] = proposal
    return result
