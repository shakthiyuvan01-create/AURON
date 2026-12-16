"""Barge-in: AURON's own echo must not keep pausing her."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402

from core.voice_activity import VadEvent, VoiceActivityDetector  # noqa: E402


class EchoFalseAlarmTests(unittest.TestCase):
    def test_short_burst_counts_as_echo_even_with_hangover(self):
        vad = VoiceActivityDetector()
        # 0.25 s of sound plus the 0.5 s hangover: duration 0.75 s, but only 0.25 s was speech.
        ended = VadEvent(ended=True, duration=0.75)
        self.assertLess(vad.speech_seconds(ended), 0.7)

    def test_real_speech_is_not_echo(self):
        vad = VoiceActivityDetector()
        self.assertGreaterEqual(vad.speech_seconds(VadEvent(ended=True, duration=1.6)), 0.7)

    def test_detector_reports_real_time_duration(self):
        vad = VoiceActivityDetector()
        tone = (3000 * np.sin(np.arange(480) * 2 * np.pi * 300 / 16000)).astype(np.int16).tobytes()
        quiet = np.zeros(480, np.int16).tobytes()
        for _ in range(8):
            vad.process(tone)
            time.sleep(0.03)
        end = None
        for _ in range(25):
            event = vad.process(quiet)
            time.sleep(0.03)
            if event.ended:
                end = event
                break
        self.assertIsNotNone(end)
        self.assertGreaterEqual(end.duration, 0.7)          # what the old check compared
        self.assertLess(vad.speech_seconds(end), 0.7)       # what it should have compared


class OwnVoiceTranscriptTests(unittest.TestCase):
    def setUp(self):
        import types as _types
        sys.modules.setdefault("sounddevice", _types.SimpleNamespace(OutputStream=object))
        from core import tts
        self.tts = tts
        tts._spoken_log.clear()
        tts.note_spoken("You bet! Artificial intelligence is the capability of computational systems "
                        "to perform tasks associated with human intelligence, such as learning.")

    def test_fragment_of_her_own_reply_is_ignored(self):
        self.assertTrue(self.tts.is_own_echo("You bet."))
        self.assertTrue(self.tts.is_own_echo("tasks associated with human intelligence such as"))

    def test_real_requests_get_through(self):
        self.assertFalse(self.tts.is_own_echo("Stop."))
        self.assertFalse(self.tts.is_own_echo("Open Google and search for Reddit"))
        self.assertFalse(self.tts.is_own_echo("what is artificial intelligence used for in hospitals"))

    def test_old_speech_is_forgotten(self):
        self.tts._spoken_log.clear()
        self.tts._spoken_log.append((time.monotonic() - 120, "you bet"))
        self.assertFalse(self.tts.is_own_echo("You bet."))


def _barge_methods():
    """Load AURON's barge-in handlers from main.py without importing the whole app."""
    import ast
    import types
    src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    wanted = {"_on_user_voice", "_note_barge_false_alarm"}
    funcs = [n for n in ast.walk(ast.parse(src))
             if isinstance(n, ast.FunctionDef) and n.name in wanted]
    module = ast.Module(body=funcs, type_ignores=[])
    ns = {"time": time}
    exec(compile(module, "main.py", "exec"), ns)
    return ns


class BargePauseDelayTests(unittest.TestCase):
    """A short burst (usually AURON's own echo) must not pause her mid-sentence."""

    def setUp(self):
        import threading
        import types
        ns = _barge_methods()
        self.calls = []
        fake_tts = types.SimpleNamespace(
            is_playing=lambda: True,
            pause_playback=lambda: self.calls.append("pause"),
            resume_playback=lambda: self.calls.append("resume"))
        sys.modules["core.tts"] = fake_tts
        import core
        self._old_tts = getattr(core, "tts", None)
        core.tts = fake_tts
        ui = types.SimpleNamespace(set_output_level=lambda *_: None, set_state=lambda *_: None)
        self.auron = types.SimpleNamespace(
            _barge_in_enabled=True, _closing=False, _barge_paused=False,
            _speaking_lock=threading.Lock(), _is_speaking=True, _barge_cut_s=1.1,
            _barge_pause_s=0.35, ui=ui, _english_only_listening=lambda: False)
        self.on_voice = types.MethodType(ns["_on_user_voice"], self.auron)

    def tearDown(self):
        import core
        sys.modules.pop("core.tts", None)
        if self._old_tts is not None:
            core.tts = self._old_tts
            sys.modules["core.tts"] = self._old_tts
        elif hasattr(core, "tts"):
            del core.tts

    def test_short_burst_does_not_pause(self):
        self.on_voice(VadEvent(started=True, speaking=True, duration=0.0))
        self.on_voice(VadEvent(speaking=True, duration=0.2))
        self.assertEqual(self.calls, [])
        self.assertFalse(self.auron._barge_paused)

    def test_sustained_talk_pauses(self):
        self.on_voice(VadEvent(started=True, speaking=True, duration=0.0))
        self.on_voice(VadEvent(speaking=True, duration=0.4))
        self.assertEqual(self.calls, ["pause"])
        self.assertTrue(self.auron._barge_paused)

    def test_echo_hold_lasts_well_past_two_minutes(self):
        ns = _barge_methods()
        import types
        auron = types.SimpleNamespace(_barge_echo_hold_s=900.0)
        note = types.MethodType(ns["_note_barge_false_alarm"], auron)
        note(); note()
        self.assertGreater(auron._barge_echo_hold_until - time.monotonic(), 600)


if __name__ == "__main__":
    unittest.main()
