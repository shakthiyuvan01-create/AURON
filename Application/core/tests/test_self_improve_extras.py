"""Tests for the self-improve additions: traceback healing helpers and the
directives adapter. These do not hit the network: the provider call in
heal.propose is mocked out.
"""
from __future__ import annotations

import io
import sys
import traceback
import types
import unittest
from pathlib import Path
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parents[2]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from core.self_improve import directives, heal       # noqa: E402
from core.self_improve.agent import PlanError          # noqa: E402


class LocateFrameTests(unittest.TestCase):
    def test_skips_site_packages(self):
        tb = ('Traceback (most recent call last):\n'
              '  File "/opt/venv/lib/python3.12/site-packages/x.py", line 10, in f\n'
              '    x()\n'
              'RuntimeError: boom\n')
        self.assertIsNone(heal.locate_frame(tb))

    def test_ignored_exceptions_return_none(self):
        tb = ('Traceback (most recent call last):\n'
              f'  File "{APP_ROOT / "core/main.py"}", line 1, in <module>\n'
              '    sys.exit(0)\n'
              'SystemExit\n')
        self.assertIsNone(heal.locate_frame(tb))

    def test_finds_innermost_auron_frame(self):
        target = APP_ROOT / "actions" / "web_search.py"
        tb = (f'Traceback (most recent call last):\n'
              f'  File "{target}", line 12, in heal_fn\n'
              f'    raise ValueError("x")\n'
              f'ValueError: x\n')
        frame = heal.locate_frame(tb)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.exc_type, "ValueError")
        self.assertEqual(frame.exc_message, "x")
        self.assertTrue(frame.rel.endswith("actions/web_search.py"))


class AstContextTests(unittest.TestCase):
    SOURCE = (
        "import os\n"
        "import sys\n"
        "\n"
        "class Widget:\n"
        "    def paint(self):\n"
        "        value = 1\n"
        "        return value + 1\n"
        "\n"
        "def helper():\n"
        "    return 42\n"
    )

    def test_returns_enclosing_method(self):
        snippet, name = heal.ast_context(self.SOURCE, 6)
        self.assertEqual(name, "paint")
        self.assertIn("def paint", snippet)
        self.assertIn("import os", snippet)

    def test_falls_back_to_window_on_syntax_error(self):
        broken = "def f(:\n    pass\n"
        snippet, name = heal.ast_context(broken, 1)
        self.assertEqual(name, "")
        self.assertIn("def f", snippet)


class ResilientReplaceTests(unittest.TestCase):
    def test_exact_match_wins(self):
        out, how = heal.resilient_replace("a = 1\nb = 2\n", "a = 1", "a = 3")
        self.assertEqual(how, "exact")
        self.assertIn("a = 3", out)

    def test_rejects_ambiguous_exact_match(self):
        with self.assertRaises(PlanError):
            heal.resilient_replace("x\nx\n", "x", "y")

    def test_normalises_line_endings(self):
        src = "a = 1\r\nb = 2\r\n"
        out, how = heal.resilient_replace(src, "a = 1\nb = 2", "a = 3\nb = 4", near_line=1)
        self.assertEqual(how, "normalised")
        self.assertIn("a = 3", out)
        self.assertIn("b = 4", out)

    def test_indent_fallback_matches_across_whitespace(self):
        src = "class C:\n    def f(self):\n        value = 1\n        return value\n"
        find = "value = 1\nreturn value"
        replace = "value = 2\nreturn value + 1"
        out, how = heal.resilient_replace(src, find, replace, near_line=3)
        self.assertEqual(how, "indent")
        self.assertIn("value = 2", out)
        self.assertIn("return value + 1", out)


class DirectivesHandleTests(unittest.TestCase):
    def setUp(self):
        import core.learned_rules as rules
        self._rules = rules
        self._save = rules._write
        self._load = rules._read
        self._store: list[dict] = []
        rules._write = lambda data: self._store.__init__(data)
        rules._read = lambda: list(self._store)

    def tearDown(self):
        self._rules._write = self._save
        self._rules._read = self._load

    def test_unknown_command_returns_none(self):
        self.assertIsNone(directives.handle("apply"))
        self.assertIsNone(directives.handle("heal last"))

    def test_rules_list_when_empty(self):
        msg = directives.handle("rules")
        self.assertIn("No standing rules yet", msg)

    def test_learn_add_toggle_remove_roundtrip(self):
        msg = directives.handle("learn always answer in English")
        self.assertIn("From now on", msg)
        listing = directives.handle("rules")
        self.assertIn("Always answer in English", listing)
        rule_id = self._store[0]["id"]
        self.assertIn("off", directives.handle(f"rule off {rule_id}"))
        self.assertFalse(self._store[0]["active"])
        self.assertIn("on", directives.handle(f"rule on {rule_id}"))
        self.assertTrue(self._store[0]["active"])
        self.assertIn("Removed", directives.handle(f"rule delete {rule_id}"))
        self.assertEqual(self._store, [])


class HealProposeTests(unittest.TestCase):
    def test_propose_uses_provider_and_builds_proposal(self):
        tb = io.StringIO()
        try:
            raise AttributeError("bogus attribute")
        except AttributeError:
            traceback.print_exc(file=tb)
        # Point the traceback at an existing AURON file we can edit.
        target = APP_ROOT / "actions" / "web_search.py"
        source = target.read_text(encoding="utf-8")
        line_hint = source.splitlines().index("def _get_base_dir() -> Path:") + 1
        fake_tb = (f'Traceback (most recent call last):\n'
                   f'  File "{target}", line {line_hint}, in _get_base_dir\n'
                   f'    None.bad\n'
                   f'AttributeError: bogus attribute\n')
        fake_reply = {
            "explanation": "Guard the call against None.",
            "find": "def _get_base_dir() -> Path:",
            "replace": "def _get_base_dir() -> Path:  # verified",
        }
        fake_ai = types.SimpleNamespace(
            generate_json=lambda *a, **k: fake_reply,
            last_used="unit-test",
        )
        with patch.dict(sys.modules, {"core.providers": types.SimpleNamespace(AI=fake_ai)}):
            proposal = heal.propose(fake_tb)
        self.assertEqual(len(proposal.changes), 1)
        self.assertTrue(proposal.changes[0].path.endswith("actions/web_search.py"))
        self.assertIn("verified", proposal.changes[0].new)
        self.assertIn("Guard the call", proposal.summary)


if __name__ == "__main__":
    unittest.main()
