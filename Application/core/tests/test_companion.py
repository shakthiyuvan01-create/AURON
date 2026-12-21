"""Companion brain: memory across sessions, mood, projects, triggers and voice."""
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.companion import Companion  # noqa: E402
from core.companion import mood, projects, triggers, voice  # noqa: E402
from core.companion.state import CompanionState  # noqa: E402


def at(hour: int, minute: int = 0) -> float:
    """A timestamp today at the given local time."""
    now = datetime.now()
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()


class CompanionTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.c = Companion(directory=self.tmp, name="Kedasu")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class MoodTest(unittest.TestCase):
    def test_reads_clear_moods(self):
        self.assertEqual(mood.detect_mood("ugh, the build is still broken")[0], "frustrated")
        self.assertEqual(mood.detect_mood("deadline is tomorrow and I'm stressed")[0], "stressed")
        self.assertEqual(mood.detect_mood("so tired, long day")[0], "tired")
        self.assertEqual(mood.detect_mood("YES it works finally!")[0], "happy")

    def test_ordinary_requests_have_no_mood(self):
        for text in ("open chrome", "what's the weather in Hyderabad", "play some music"):
            self.assertIsNone(mood.detect_mood(text), text)

    def test_negated_praise_is_not_happy(self):
        found = mood.detect_mood("it's not perfect")
        self.assertTrue(found is None or found[0] != "happy")


class ProjectTest(unittest.TestCase):
    def test_from_speech(self):
        self.assertEqual(projects.from_text("I'm working on the payments app today"), "payments")
        self.assertEqual(projects.from_text("let's fix my auron project"), "auron")
        self.assertIsNone(projects.from_text("I'm working on it"))

    def test_known_project_mentioned_by_name(self):
        self.assertEqual(projects.from_text("is Ira still slow?", known=["ira"]), "ira")

    def test_from_paths(self):
        self.assertEqual(projects.from_path(r"C:\Users\shakt\Downloads\IRA\main.py"), "ira")
        self.assertEqual(projects.from_path("/home/k/code/auron/src"), "auron")
        self.assertEqual(projects.from_tool_args({"command": "npm run build", "cwd": r"D:\dev\shop-site"}),
                         "shop-site")


class StateTest(CompanionTestCase):
    def test_survives_restart(self):
        self.c.observe_user("ugh, working on the auron project and it keeps crashing")
        again = Companion(directory=self.tmp, name="Kedasu")
        self.assertIn("auron", again.state.project_names())
        self.assertEqual(again.state.recent_mood()["mood"], "frustrated")

    def test_damaged_file_starts_fresh(self):
        (self.tmp / "companion_state.json").write_text("{not json", encoding="utf-8")
        fresh = CompanionState(self.tmp)
        self.assertEqual(fresh.data["projects"], {})

    def test_success_settles_earlier_failure(self):
        args = {"command": "npm run build", "cwd": r"D:\dev\shop"}
        self.c.observe_tool("run_command", args, "cmd command finished (exit code 1) in D:\\dev\\shop:\nERR")
        self.assertEqual(len(self.c.state.open_issues()), 1)
        self.assertEqual(self.c.state.data["projects"]["shop"]["last_status"], "build failing")
        self.c.observe_tool("run_command", args, "cmd command finished (success) in D:\\dev\\shop:\nok")
        self.assertEqual(self.c.state.open_issues(), [])
        self.assertEqual(self.c.state.data["projects"]["shop"]["last_status"], "build passing")

    def test_internal_prompts_are_not_the_user(self):
        self.c.observe_user("[BACKGROUND TASK FAILED] ugh broken")
        self.assertEqual(self.c.state.data["moods"], [])


class ToolNoteTest(CompanionTestCase):
    def test_failed_build_asks_for_diagnosis(self):
        note = self.c.observe_tool("run_command", {"command": "pytest -q"},
                                   "powershell command finished (exit code 2):\nImportError: x")
        self.assertIn("most likely cause", note)
        self.assertIn("Kedasu", note)

    def test_success_adds_nothing(self):
        self.assertEqual(self.c.observe_tool("open_app", {"app_name": "chrome"}, "status=done action=open_app"), "")

    def test_outcome_failures_and_exceptions(self):
        self.assertTrue(triggers.is_failure("status=failed action=open_app reason=x"))
        self.assertTrue(triggers.is_failure("Tool 'web_search' failed: boom"))
        self.assertFalse(triggers.is_failure("status=done action=x"))

    def test_memory_tools_are_not_actions(self):
        self.c.observe_tool("save_memory", {"key": "a"}, "ok")
        self.assertEqual(self.c.state.recent_actions(), [])


class ContextTest(CompanionTestCase):
    def test_empty_when_nothing_known(self):
        self.assertEqual(self.c.context_message(), "")

    def test_mentions_projects_mood_and_issues(self):
        self.c.observe_user("I'm working on the ira project, so annoying, it keeps failing")
        self.c.observe_tool("run_command", {"command": "pytest", "cwd": "/code/ira"},
                            "cmd command finished (exit code 1):\nFAILED")
        text = self.c.context_message()
        self.assertIn("ira", text)
        self.assertIn("frustrated", text)
        self.assertIn("Unresolved", text)

    def test_persona_uses_the_name_and_trusts(self):
        block = self.c.system_block()
        self.assertIn("Kedasu", block)
        self.assertIn("Don't ask \"are you sure?\"", block)


class TriggerTest(CompanionTestCase):
    def test_welcome_back_after_hours_away(self):
        self.c.observe_user("working on the ira project", now=time.time() - 10 * 3600)
        prompt = self.c.start_session()
        self.assertIsNotNone(prompt)
        self.assertIn("Kedasu", prompt)
        self.assertIn("ira", prompt)

    def test_no_welcome_after_a_short_break(self):
        self.c.observe_user("working on the ira project", now=time.time() - 600)
        self.assertIsNone(self.c.start_session())

    def test_open_issue_is_raised_once(self):
        now = at(15)
        self.c.state.start_session(now - 3600)
        self.c.observe_tool("run_command", {"command": "npm run build"},
                            "cmd command finished (exit code 1):\nerr", now=now - 600)
        first = self.c.next_nudge(idle_s=200, now=now)
        self.assertIn("failed", first)
        self.assertIsNone(self.c.next_nudge(idle_s=260, now=now + 60))

    def test_no_nudge_mid_conversation_or_when_away(self):
        now = at(2)          # late night
        self.c.state.start_session(now - 600)
        self.assertIsNone(self.c.next_nudge(idle_s=10, now=now))
        self.assertIsNone(self.c.next_nudge(idle_s=3 * 3600, now=now))
        self.assertIn("still up", self.c.next_nudge(idle_s=200, now=now))

    def test_mood_follow_up(self):
        now = at(16)
        self.c.state.start_session(now - 1800)
        self.c.observe_user("ugh this is so annoying", now=now - 600)
        self.assertIn("frustrated", self.c.next_nudge(idle_s=400, now=now))

    def test_long_session_break(self):
        now = at(16)
        self.c.state.start_session(now - 4 * 3600)
        self.assertIn("break", self.c.next_nudge(idle_s=200, now=now))


class VoiceTest(unittest.TestCase):
    def test_contractions(self):
        self.assertEqual(voice.speakable("It is done. I will open it."), "It's done. I'll open it.")
        self.assertEqual(voice.speakable("I do not know."), "I don't know.")

    def test_no_contraction_at_sentence_end(self):
        self.assertEqual(voice.speakable("I know what it is."), "I know what it is.")
        self.assertEqual(voice.speakable("Yes, I am."), "Yes, I am.")

    def test_drops_stiff_phrases(self):
        self.assertEqual(voice.speakable("As an AI, I am unable to do that."), "I can't do that.")

    def test_code_is_untouched(self):
        text = "```py\nit is = 1\n```"
        self.assertEqual(voice.speakable(text), text)

    def test_tone(self):
        self.assertEqual(voice.tone_of("The build failed with an import error."), "serious")
        self.assertEqual(voice.tone_of("All tests passed."), "upbeat")
        self.assertEqual(voice.tone_of("All tests passed.", "tired"), "gentle")
        self.assertEqual(voice.tone_of("All tests passed.", "stressed"), "neutral")
        self.assertLess(voice.speed_factor("serious"), 1.0)
        self.assertGreater(voice.speed_factor("upbeat"), 1.0)


if __name__ == "__main__":
    unittest.main()
