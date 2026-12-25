"""Unit tests for the safe JSON desktop action executor (no exec/eval)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from actions import desktop  # noqa: E402


class SafeDesktopActionTests(unittest.TestCase):
    def test_no_exec_or_eval_in_desktop_module(self):
        source = Path(desktop.__file__).read_text(encoding="utf-8")
        self.assertNotIn("exec(compile(", source)
        self.assertNotIn("_build_sandbox", source)

    def test_unsafe_and_invalid_plans_refused(self):
        self.assertIn("cannot be performed safely", desktop._execute_action_plan("UNSAFE"))
        self.assertIn("Could not parse", desktop._execute_action_plan("print('hi')"))
        self.assertIn("unsupported desktop action", desktop._execute_action_plan(json.dumps([{"op": "delete_all"}])))
        self.assertIn("maximum of 20", desktop._execute_action_plan(json.dumps([{"op": "wait", "seconds": 0}] * 21)))

    def test_copy_file_refuses_paths_outside_home(self):
        with tempfile.TemporaryDirectory() as home_dir, tempfile.TemporaryDirectory() as outside_dir:
            src = Path(outside_dir) / "secret.txt"
            src.write_text("nope", encoding="utf-8")
            dst = Path(home_dir) / "secret.txt"
            with mock.patch.object(Path, "home", return_value=Path(home_dir)):
                res = desktop._execute_action_plan(json.dumps([{"op": "copy_file", "src": str(src), "dst": str(dst)}]))
            self.assertIn("must stay inside your home folder", res)
            self.assertFalse(dst.exists())

    def test_copy_file_and_disk_usage_inside_home(self):
        with tempfile.TemporaryDirectory() as home_dir:
            src = Path(home_dir) / "a.txt"
            src.write_text("hello", encoding="utf-8")
            dst = Path(home_dir) / "sub" / "b.txt"
            plan = json.dumps([
                {"op": "copy_file", "src": str(src), "dst": str(dst)},
                {"op": "disk_usage"},
            ])
            with mock.patch.object(Path, "home", return_value=Path(home_dir)):
                res = desktop._execute_action_plan(plan)
            self.assertIn("Copied a.txt", res)
            self.assertIn("Disk free:", res)
            self.assertEqual(dst.read_text(encoding="utf-8"), "hello")

    def test_fenced_json_is_accepted(self):
        raw = '```json\n[{"op": "wait", "seconds": 0}]\n```'
        self.assertIn("Waited 0.0s", desktop._execute_action_plan(raw))


if __name__ == "__main__":
    unittest.main()
