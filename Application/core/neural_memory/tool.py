"""The ``neural_memory`` tool: how the chat model (and so the user, by voice) reaches memory."""
from __future__ import annotations

from .engine import ago
from .store import KINDS

DECLARATION = {
    "name": "neural_memory",
    "description": (
        "AURON's long-term memory of past conversations, facts, preferences, projects, people "
        "and lessons, searched by meaning. Relevant memories are already added to each turn, so "
        "only call this to: recall something specific the user asks about ('what did we try last "
        "time?'); remember something important ('remember that...', or a durable fact you learned); "
        "link two memories ('no GPU' affects 'voice choice'); correct or forget memories the user "
        "asks about; pause or resume memory; or open the Memory window so the user can browse, "
        "edit and delete memories. Call silently and use the results naturally."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "recall | remember | edit | forget | link | open | pause | resume | stats",
            },
            "query": {"type": "STRING", "description": "recall: what to look for. forget: describes the memory to forget"},
            "text": {"type": "STRING", "description": "remember / edit: the memory, as a short third-person statement"},
            "kind": {"type": "STRING", "description": "remember: " + " | ".join(k for k in KINDS if k != "exchange")},
            "id": {"type": "INTEGER", "description": "edit / forget / link: the memory id (from recall)"},
            "to_id": {"type": "INTEGER", "description": "link: the other memory's id"},
            "relation": {"type": "STRING", "description": "link: e.g. affects, caused_by, part_of, related"},
        },
        "required": ["action"],
    },
}


def run(memory, args: dict, open_window=None) -> dict:
    """Do what ``args`` asks; always returns a JSON-able dict with ``ok``."""
    action = str(args.get("action") or "").strip().lower()
    try:
        if action == "recall":
            query = str(args.get("query") or "")
            hits = memory.search(query, k=8)
            return {"ok": True, "memories": [
                {"id": m.id, "kind": m.kind, "text": m.text, "when": ago(m.created),
                 "linked": [{"id": l["id"], "relation": l["relation"], "text": l["text"]}
                            for l in memory.store.links_of(m.id) if l["relation"] != "said_in"][:3]}
                for m, _ in hits]} if hits else {"ok": True, "memories": [], "message": "Nothing remembered about that."}
        if action == "remember":
            text = str(args.get("text") or args.get("query") or "").strip()
            if not text:
                return {"ok": False, "error": "Nothing to remember."}
            memory_id, status = memory.remember(text, str(args.get("kind") or "fact"),
                                                importance=0.85, source="assistant")
            return {"ok": True, "id": memory_id, "status": status}
        if action == "edit":
            ok = memory.edit(int(args["id"]), str(args.get("text") or ""))
            return {"ok": ok, **({} if ok else {"error": "No memory with that id."})}
        if action == "forget":
            if args.get("id") is not None:
                count = memory.forget([int(args["id"])])
                return {"ok": bool(count), "forgotten": count}
            removed = memory.forget_matching(str(args.get("query") or ""))
            return {"ok": bool(removed), "forgotten": [m.text for m in removed]} if removed else \
                {"ok": False, "error": "No memory matched closely enough; recall first and forget by id."}
        if action == "link":
            ok = memory.link(int(args["id"]), int(args["to_id"]), str(args.get("relation") or "related"))
            return {"ok": ok}
        if action == "pause":
            memory.pause()
            return {"ok": True, "message": "Memory paused: nothing new is saved until resumed."}
        if action == "resume":
            memory.resume()
            return {"ok": True, "message": "Memory is on again."}
        if action == "open":
            if open_window is None:
                return {"ok": False, "error": "The Memory window isn't available here."}
            open_window()
            return {"ok": True, "message": "Opened the Memory window."}
        if action == "stats":
            return {"ok": True, **memory.stats()}
        return {"ok": False, "error": f"Unknown action '{action}'."}
    except (KeyError, ValueError, TypeError) as exc:
        return {"ok": False, "error": f"Bad arguments: {exc}"}
