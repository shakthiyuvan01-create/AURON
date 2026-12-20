"""Quick notes: "remember this ...", recall by topic, delete, and persistence."""
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import quick_notes as qn  # noqa: E402


class QuickNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        qn.set_path(self.tmp / "notes.json")
        qn.take_pending()

    def tearDown(self):
        qn.set_path(None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_phrases(self):
        m = qn.match
        self.assertEqual(m("Auron, remember this: the spare key is under the blue pot"),
                         {"action": "save", "text": "the spare key is under the blue pot"})
        self.assertEqual(m("remember that my locker code is 4412."),
                         {"action": "save", "text": "my locker code is 4412"})
        self.assertEqual(m("please make a note that the plumber comes Friday")["text"],
                         "the plumber comes Friday")
        self.assertEqual(m("don't let me forget to call mom")["text"], "to call mom")
        self.assertEqual(m("Remember this note."), {"action": "await"})
        self.assertEqual(m("remember this"), {"action": "await"})

    def test_not_notes(self):
        for text in ("remember to call mom at 5", "do you remember my name", "what's the weather",
                     "open chrome", "ask my notes about python", "what do my notes say about tea"):
            self.assertIsNone(qn.match(text), text)

    def test_recall_phrases(self):
        m = qn.match
        self.assertEqual(m("What did I ask you to remember?"), {"action": "recall"})
        self.assertEqual(m("read my notes"), {"action": "recall"})
        self.assertEqual(m("what's my note about the spare key?"), {"action": "recall", "query": "spare key"})
        self.assertEqual(m("what did I tell you to remember about the plumber"),
                         {"action": "recall", "query": "plumber"})
        self.assertEqual(m("forget my note about the plumber"), {"action": "delete", "query": "plumber"})
        self.assertEqual(m("delete my last note"), {"action": "delete_last"})

    def test_bare_remember_then_next_sentence(self):
        self.assertIn("What should I remember", qn.handle(qn.match("Remember this note.")))
        self.assertTrue(qn.take_pending())
        self.assertEqual(qn.match("the wifi password is tiger42", pending=True),
                         {"action": "save", "text": "the wifi password is tiger42"})
        self.assertEqual(qn.match("never mind", pending=True), {"action": "cancel"})

    def test_save_recall_delete_and_persist(self):
        reply = qn.handle({"action": "save", "text": "the spare key is under the blue pot"})
        self.assertIn("The spare key is under the blue pot.", reply)
        qn.handle({"action": "save", "text": "plumber comes Friday at 10"})
        qn.handle({"action": "save", "text": "wifi password is tiger42"})

        # Survives a "restart": everything is read back from the file.
        self.assertTrue((self.tmp / "notes.json").exists())
        notes = qn.all_notes()
        self.assertEqual(len(notes), 3)
        self.assertTrue(all(n["created"] for n in notes))

        self.assertIn("tiger42", qn.handle({"action": "recall", "query": "wifi passwords"}))
        self.assertIn("blue pot", qn.handle({"action": "recall", "query": "keys"}))
        self.assertIn("don't have a note about", qn.handle({"action": "recall", "query": "bananas"}))
        everything = qn.handle({"action": "recall"})
        self.assertIn("3 notes", everything)
        self.assertIn("plumber", everything.lower())

        self.assertIn("plumber", qn.handle({"action": "delete", "query": "plumber"}).lower())
        self.assertEqual(len(qn.all_notes()), 2)
        self.assertIn("tiger42", qn.handle({"action": "delete_last"}))
        self.assertEqual([n["text"] for n in qn.all_notes()], ["The spare key is under the blue pot"])
        self.assertEqual(qn.clear(), 1)
        self.assertIn("haven't asked me", qn.handle({"action": "recall"}))

    def test_when(self):
        now = datetime(2026, 12, 20, 15, 0)
        self.assertEqual(qn.when({"created": "2026-12-20T09:05:00"}, now), "today at 9:05 AM")
        self.assertEqual(qn.when({"created": (now - timedelta(days=1)).isoformat()}, now), "yesterday at 3:00 PM")
        self.assertEqual(qn.when({"created": "2026-12-04T20:00:00"}, now), "on 4 Dec at 8:00 PM")

    def test_corrupt_file_is_ignored(self):
        (self.tmp / "notes.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(qn.all_notes(), [])
        self.assertIsNotNone(qn.add("still works"))


if __name__ == "__main__":
    unittest.main()
