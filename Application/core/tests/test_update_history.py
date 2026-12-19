"""Offline tests for Settings › Updates › history."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import update_apply, update_history as uh, updater  # noqa: E402


def _commit(sha, msg, date="2026-12-19T10:00:00Z"):
    return {"sha": sha, "html_url": f"https://github.com/x/y/commit/{sha}",
            "commit": {"message": msg, "author": {"name": "Kedasu", "date": date},
                       "committer": {"date": date}}}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.file = self.tmp / "history.json"

    def test_repeated_checks_collapse_into_one_line(self):
        uh.record("check", True, detail="up to date", path=self.file)
        uh.record("check", True, detail="up to date", path=self.file)
        uh.record("check", False, detail="offline", path=self.file)
        data = json.loads(self.file.read_text())
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["count"], 2)
        self.assertIn("2 times", uh.describe(data[0]))
        self.assertEqual(uh.describe(data[1]), "Checked for updates: failed (offline)")

    def test_reads_commit_messages_and_marks_status(self):
        raw = [
            _commit("c3", "Add update history to settings\n\nShows each update."),
            _commit("c2", "Merge pull request #44 from a/b\n\nFaster voice\n\nCo-Authored-By: x"),
            _commit("m1", "Merge remote-tracking branch 'origin/main' into b"),
            _commit("c1", "Fix wake word"),
        ]
        with mock.patch.object(updater, "_get_json", return_value=raw):
            commits = uh.fetch_commits()
        self.assertEqual(commits[1]["title"], "Faster voice")
        self.assertEqual(commits[0]["details"], "Shows each update.")
        local = [{"event": "install", "ok": False, "sha": "c3", "time": 1.0},
                 {"event": "install", "ok": True, "sha": "c2", "time": 2.0}]
        rows = uh.classify(commits, "c2", local)
        self.assertEqual([r["sha"] for r in rows], ["c3", "c2", "c1"])     # merge noise dropped
        self.assertEqual([r["status"] for r in rows], [uh.FAILED, uh.CURRENT, uh.INCLUDED])
        self.assertEqual(rows[1]["installed_at"], 2.0)

    def test_installer_writes_history(self):
        updates = self.tmp / "updates"
        updates.mkdir()
        update_apply.save_result(updates, {"ok": False, "sha": "abc", "version": "1.0.9",
                                           "time": 5.0, "error": "disk full"})
        with mock.patch.object(updater, "last_result", return_value={}):
            local = uh.load_local(updates / "history.json")
        self.assertEqual(len(local), 1)
        self.assertEqual(uh.describe(local[0]), "Installed update v1.0.9: failed (disk full)")

    def test_time_is_local_and_readable(self):
        self.assertIn("2026", uh.fmt_time("2026-12-19T14:21:04Z"))
        self.assertEqual(uh.fmt_time(""), "")


if __name__ == "__main__":
    unittest.main()
