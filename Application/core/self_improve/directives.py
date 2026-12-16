"""Behavioural directives for the Self Improve panel.

A thin surface on top of `core.learned_rules` so the panel can show, add,
toggle and remove the standing instructions the user has taught AURON, without
reaching into the tool used by the chat model.

Everything is plain text. The storage, the prompt injection and the
conversational detection live in `core.learned_rules`; this module only turns
its data into messages the panel renders.
"""
from __future__ import annotations

from core import learned_rules as _rules


def summary() -> str:
    """One-line status for the panel's `status` command."""
    active = _rules.list_rules(active_only=True)
    total = len(_rules.list_rules())
    if total == 0:
        return "No standing rules learnt yet."
    off = total - len(active)
    tail = f", {off} off" if off else ""
    return f"{len(active)} active rule{'s' if len(active) != 1 else ''}{tail}."


def listing() -> str:
    """Formatted list of every rule, newest last."""
    rules = _rules.list_rules()
    if not rules:
        return ("No standing rules yet. Teach me one with "
                "'learn <text>' or say 'from now on, …' in chat.")
    out = ["Standing rules:"]
    for r in rules:
        state = "" if r.get("active", True) else "  (off)"
        out.append(f"  {r.get('id', '??')}  {r.get('rule', '').strip()}{state}")
    return "\n".join(out)


def add(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return "Say the rule after 'learn', for example: learn always answer in English."
    result = _rules.add_rule(text, origin="self_improve_panel")
    return result["message"]


def toggle(rule_id: str, on: bool) -> str:
    rule_id = (rule_id or "").strip()
    if not rule_id:
        return "Which rule? Say the id from 'rules'."
    return _rules.set_active(rule_id, on)["message"]


def remove(rule_id: str) -> str:
    rule_id = (rule_id or "").strip()
    if not rule_id:
        return "Which rule? Say the id from 'rules'."
    return _rules.delete_rule(rule_id)["message"]


def handle(command: str) -> str | None:
    """Return a response for a rules-related panel command, or None if the
    command is for something else.

    Recognised forms:
        rules                       list every rule
        learn <text>                add a rule
        rule add <text>             add a rule (verbose)
        rule off <id>  / disable    turn a rule off
        rule on  <id>  / enable     turn a rule back on
        rule delete <id> / remove   remove a rule
    """
    raw = (command or "").strip()
    if not raw:
        return None
    low = raw.lower()

    if low in ("rules", "rule", "rules list", "list rules"):
        return listing()
    if low.startswith("learn "):
        return add(raw[6:])
    if low.startswith("rule add "):
        return add(raw[9:])
    if low.startswith("rule off ") or low.startswith("rule disable "):
        return toggle(raw.split(maxsplit=2)[2] if len(raw.split()) > 2 else "", on=False)
    if low.startswith("rule on ") or low.startswith("rule enable "):
        return toggle(raw.split(maxsplit=2)[2] if len(raw.split()) > 2 else "", on=True)
    if low.startswith("rule delete ") or low.startswith("rule remove ") or low.startswith("forget "):
        parts = raw.split(maxsplit=1 if low.startswith("forget ") else 2)
        rid = parts[-1] if parts else ""
        return remove(rid)
    return None
