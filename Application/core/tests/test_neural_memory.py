"""Neural Memory 2.0: storage, extraction, recall by meaning, links and the user's controls.

These run on the built-in word matcher (no model download). The bge model is
covered by the same code paths; only the vectors differ.
"""
import json
import time

import pytest

from core.neural_memory import extract, tool, window
from core.neural_memory.engine import NeuralMemory, ago

OLD = time.time() - 20 * 86400


@pytest.fixture()
def mem(tmp_path):
    m = NeuralMemory(tmp_path / "nm.db", use_model=False, user_name=lambda: "Kedasu")
    yield m
    m.store.close()


def kinds_texts(m):
    return {(x.kind, x.text) for x in m.store.list(limit=100)}


# -- extraction ----------------------------------------------------------------
@pytest.mark.parametrize("said, kind, text", [
    ("I prefer short answers.", "preference", "Kedasu prefers short answers"),
    ("I don't like long explanations", "preference", "Kedasu doesn't like long explanations"),
    ("My favourite editor is VS Code", "preference", "Kedasu's favourite editor is VS Code"),
    ("I'm building a phone remote for AURON", "project", "Kedasu is working on a phone remote for AURON"),
    ("My brother is called Arun.", "person", "Kedasu's brother is Arun"),
    ("I use VS Code for everything", "fact", "Kedasu uses VS Code for everything"),
    ("remember that the router password is on the fridge", "fact", "The router password is on the fridge"),
])
def test_extracts_facts_from_what_the_user_says(said, kind, text):
    found = extract.from_user(said, "Kedasu")
    assert [(c.kind, c.text) for c in found] == [(kind, text)]


@pytest.mark.parametrize("said", [
    "what is the weather?", "Do you like pizza", "If I had a GPU I'd use it", "I am tired today", "ok",
])
def test_ignores_questions_hypotheticals_and_small_talk(said):
    assert extract.from_user(said, "Kedasu") == []


def test_reason_is_kept_and_linked():
    [c] = extract.from_user("My laptop has no GPU, so the voice should run on the CPU.", "Kedasu")
    assert c.text == "Kedasu's laptop has no GPU so the voice should run on the CPU"
    assert [(r, o.text) for r, o in c.links] == [("explained_by", "Kedasu's laptop has no GPU")]


def test_lessons_come_from_replies_too():
    [c] = extract.from_reply("Kokoro crashed because onnxruntime-gpu needs CUDA. Want me to switch back?", "Kedasu")
    assert c.kind == "lesson" and c.text.startswith("Kokoro crashed because")


# -- storing -------------------------------------------------------------------
def test_duplicate_refreshes_instead_of_adding(mem):
    a, first = mem.remember("Kedasu prefers short answers", "preference")
    b, second = mem.remember("kedasu prefers short answers", "preference")
    assert (first, second) == ("added", "updated") and a == b
    assert len(mem.store.list()) == 1


def test_observe_exchange_stores_facts_exchange_and_links(mem):
    ids = mem.observe_exchange("My laptop has no GPU, so the voice should run on the CPU.",
                               "Got it, Kokoro stays on the CPU.", when=OLD)
    assert len(ids) == 2
    stored = kinds_texts(mem)
    assert ("fact", "Kedasu's laptop has no GPU") in stored
    assert any(k == "exchange" for k, _ in stored)
    main = mem.store.find_text("fact", "Kedasu's laptop has no GPU so the voice should run on the CPU")
    relations = {l["relation"] for l in mem.store.links_of(main.id)}
    assert {"explained_by", "said_in"} <= relations
    assert all(m.created < time.time() - 86400 for m in mem.store.list())   # backdated


def test_trivial_turns_are_not_stored(mem):
    assert mem.observe_exchange("thanks", "Any time.") == []


def test_paused_memory_saves_nothing(mem):
    mem.pause()
    assert mem.observe_exchange("I prefer short answers.", "Sure.") == []
    mem.resume()
    assert mem.observe_exchange("I prefer short answers.", "Sure.")


# -- recall --------------------------------------------------------------------
def test_recall_surfaces_the_old_failure_with_its_reason(mem):
    mem.observe_exchange("Can you set up the Kokoro voice with onnxruntime-gpu?",
                         "Kokoro crashed because onnxruntime-gpu needs CUDA and your laptop has no GPU.", when=OLD)
    mem.observe_exchange("I prefer short answers.", "Short it is.", when=OLD)
    note = mem.context_message("Should we try onnxruntime-gpu for Kokoro again?")
    assert "LONG-TERM MEMORY" in note
    assert "Kokoro crashed because onnxruntime-gpu needs CUDA" in note
    assert "short answers" not in note
    assert "weeks ago" in note


def test_recall_skips_exchanges_already_in_recent_history(mem):
    mem.observe_exchange("Tell me about the phone remote pairing code", "It is six digits and expires.")
    assert all(r["kind"] != "exchange" for r in mem.recall("phone remote pairing code"))


def test_nothing_relevant_means_no_note(mem):
    mem.observe_exchange("I prefer short answers.", "Sure.", when=OLD)
    assert mem.context_message("Play some lofi music on YouTube") == ""
    assert mem.context_message("ok") == ""


def test_recall_counts_are_tracked(mem):
    memory_id, _ = mem.remember("Kedasu's laptop has no GPU", "fact")
    mem.recall("does my laptop have a GPU")
    assert mem.store.get(memory_id).recall_count == 1


# -- user controls -------------------------------------------------------------
def test_edit_reembeds_so_search_follows_the_new_text(mem):
    memory_id, _ = mem.remember("Kedasu's laptop has no GPU", "fact")
    assert mem.edit(memory_id, "Kedasu bought an RTX 4060 graphics card")
    assert mem.search("RTX 4060 graphics card")[0][0].id == memory_id
    assert not mem.edit(memory_id, "   ")


def test_forget_by_id_and_by_description(mem):
    a, _ = mem.remember("The router password is on the fridge", "fact")
    b, _ = mem.remember("Kedasu's brother is Arun", "person")
    mem.store.link(a, b, "related")
    assert mem.forget([a]) == 1 and mem.store.get(a) is None
    assert mem.store.links_of(b) == []
    removed = mem.forget_matching("my brother Arun")
    assert [m.id for m in removed] == [b]
    assert mem.forget_matching("something never said") == []


def test_forget_all_and_export(mem, tmp_path):
    mem.observe_exchange("I prefer short answers.", "Sure.")
    out = tmp_path / "export.json"
    assert mem.export(out) == len(json.loads(out.read_text()))
    assert mem.forget_all() > 0 and mem.stats()["total"] == 0


def test_backfill_imports_old_chats_and_notes_once(mem, tmp_path):
    log = tmp_path / "chat_history.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in [
        {"ts": "2026-10-01T10:00:00", "role": "Kedasu", "text": "I'm building a phone remote for AURON"},
        {"ts": "2026-10-01T10:00:05", "role": "AURON", "text": "Love it. Want pairing by QR code?"},
    ]), encoding="utf-8")
    added = mem.backfill(log, ["Kedasu works late at night"])
    assert added >= 3
    assert ("project", "Kedasu is working on a phone remote for AURON") in kinds_texts(mem)
    assert mem.store.get_meta("backfill_v1") == "done"


def test_ago():
    now = 1_000_000.0
    assert ago(now - 30, now) == "just now"
    assert ago(now - 86400, now) == "yesterday"
    assert ago(now - 3 * 7 * 86400, now) == "3 weeks ago"


# -- tool and window -----------------------------------------------------------
def test_tool_remember_recall_link_forget(mem):
    r = tool.run(mem, {"action": "remember", "text": "Kedasu's laptop has no GPU", "kind": "fact"})
    s = tool.run(mem, {"action": "remember", "text": "Voice runs on Kokoro CPU", "kind": "preference"})
    assert tool.run(mem, {"action": "link", "id": r["id"], "to_id": s["id"], "relation": "affects"})["ok"]
    hits = tool.run(mem, {"action": "recall", "query": "laptop GPU"})["memories"]
    assert hits[0]["id"] == r["id"] and hits[0]["linked"][0]["relation"] == "affects"
    assert tool.run(mem, {"action": "forget", "id": r["id"]})["forgotten"] == 1
    assert not tool.run(mem, {"action": "dance"})["ok"]
    assert not tool.run(mem, {"action": "open"})["ok"]          # no window here
    opened = []
    assert tool.run(mem, {"action": "open"}, open_window=lambda: opened.append(1))["ok"] and opened


def test_window_requests(mem):
    memory_id, _ = mem.remember("Kedasu prefers short answers", "preference")
    listed = window.handle(mem, "list", {})
    assert listed["items"][0]["text"] == "Kedasu prefers short answers" and listed["stats"]["total"] == 1
    assert window.handle(mem, "save", {"id": memory_id, "text": "Kedasu prefers detailed answers"})["ok"]
    assert window.handle(mem, "pin", {"id": memory_id, "pinned": True})["ok"]
    item = window.handle(mem, "get", {"id": memory_id})["item"]
    assert item["pinned"] and item["text"] == "Kedasu prefers detailed answers"
    assert not window.handle(mem, "forget_all", {})["ok"]          # needs the typed confirmation
    assert window.handle(mem, "forget", {"id": memory_id})["ok"]
    assert window.handle(mem, "list", {"query": "answers"})["items"] == []
