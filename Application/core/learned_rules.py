"""Standing instructions the user teaches AURON ("from now on, ...").

Rules live in core/config/learned_rules.json (ignored by Git) and the active
ones are appended to every system prompt. AURON only picks a rule up on its own
when the user states it outright; anything else goes through the
`learned_rules` tool so the model decides.
"""
from __future__ import annotations

from core import app_paths as _app_paths
import json
import re
import secrets
import threading
import time
from pathlib import Path

RULES_FILE = _app_paths.config_dir() / "learned_rules.json"
PROMPT_LIMIT = 25

_guard = threading.RLock()


# -- storage -----------------------------------------------------------------

def _read() -> list[dict]:
    try:
        rules = json.loads(RULES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rules if isinstance(r, dict)] if isinstance(rules, list) else []


def _write(rules: list[dict]) -> None:
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    staging = RULES_FILE.with_name(RULES_FILE.name + ".new")
    staging.write_text(json.dumps(rules, indent=2, ensure_ascii=False), encoding="utf-8")
    staging.replace(RULES_FILE)


def _tidy(text: str) -> str:
    text = re.sub(r"\s+", " ", text or "").strip().rstrip(".!")
    return text[:1].upper() + text[1:]


def _result(ok: bool, message: str, rule: dict | None = None) -> dict:
    out = {"ok": ok, "message": message}
    if rule is not None:
        out["rule"] = rule
    return out


# -- public API --------------------------------------------------------------

def list_rules(active_only: bool = False) -> list[dict]:
    rules = _read()
    return [r for r in rules if r.get("active", True)] if active_only else rules


def add_rule(text: str, origin: str = "user") -> dict:
    text = _tidy(text)
    if len(text) < 4:
        return _result(False, "That rule is too short to keep.")
    with _guard:
        rules = _read()
        existing = next((r for r in rules if r.get("rule", "").casefold() == text.casefold()), None)
        if existing:
            existing["active"] = True
            _write(rules)
            return _result(True, f"I already follow this: {existing['rule']}", existing)
        rule = {"id": secrets.token_hex(3), "rule": text, "origin": origin,
                "active": True, "created_at": time.time()}
        _write(rules + [rule])
    return _result(True, f"Got it. From now on: {text}", rule)


def set_active(rule_id: str, active: bool) -> dict:
    with _guard:
        rules = _read()
        for rule in rules:
            if rule.get("id") == rule_id:
                rule["active"] = bool(active)
                _write(rules)
                return _result(True, f"Rule {rule_id} is {'on' if active else 'off'}.", rule)
    return _result(False, f"No rule with id {rule_id}.")


def delete_rule(rule_id: str) -> dict:
    with _guard:
        rules = _read()
        remaining = [r for r in rules if r.get("id") != rule_id]
        if len(remaining) == len(rules):
            return _result(False, f"No rule with id {rule_id}.")
        _write(remaining)
    return _result(True, f"Removed rule {rule_id}.")


def prompt_section() -> str:
    """The active rules as a system-prompt block, or "" when there are none."""
    texts = [r["rule"] for r in list_rules(active_only=True) if r.get("rule")]
    if not texts:
        return ""
    body = "\n".join(f"- {t}" for t in texts[-PROMPT_LIMIT:])
    return f"\nStanding instructions the user taught you (follow them):\n{body}\n"


# -- learning from speech ----------------------------------------------------

_LEAD_INS = ("from now on", "going forward", "in future", "in the future")
_STANDALONE = ("always", "never")


def learn_from_utterance(text: str) -> dict | None:
    """Save a rule if `text` states one explicitly; otherwise return None."""
    said = (text or "").strip()
    if "?" in said or len(said.split()) < 4:
        return None
    low = said.lower()
    if re.match(r"never\s*mind\b", low):
        return None
    rule = None
    for lead in _LEAD_INS:
        if low.startswith(lead):
            rule = said[len(lead):].lstrip(" ,:;-")
            break
    else:
        first = low.split(maxsplit=1)[0].strip(",")
        if first in _STANDALONE:
            rule = said
    if not rule:
        return None
    saved = add_rule(rule, origin="conversation")
    return saved.get("rule") if saved["ok"] else None


# -- tool --------------------------------------------------------------------

def learned_rules(parameters: dict | None = None) -> str:
    args = parameters or {}
    action = str(args.get("action") or "list").strip().lower()
    rule_id = str(args.get("id") or "")
    if action == "add":
        return add_rule(str(args.get("rule") or ""))["message"]
    if action in ("delete", "remove"):
        return delete_rule(rule_id)["message"]
    if action in ("enable", "disable"):
        return set_active(rule_id, action == "enable")["message"]
    rules = list_rules()
    if not rules:
        return "You haven't taught me any standing rules yet."
    lines = [f"{r['id']}: {r['rule']}" + ("" if r.get("active", True) else " (off)") for r in rules]
    return "Your rules:\n" + "\n".join(lines)


TOOL = {
    "name": "learned_rules",
    "description": (
        "Manage standing instructions the user wants AURON to always follow "
        "(for example 'always reply in English', 'never open Edge'). "
        "Use add when the user states a lasting preference; list, delete, enable or disable otherwise."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add | list | delete | enable | disable"},
            "rule": {"type": "STRING", "description": "The rule text, for add"},
            "id": {"type": "STRING", "description": "Rule id, for delete, enable or disable"},
        },
        "required": ["action"],
    },
    "handler": learned_rules,
}
