"""Kokoro is AURON's default voice, paced to sound warm, and a broken PyTorch
gives a clear message instead of a crash deep inside Kokoro."""
import builtins
import sys
import types

import numpy as np
import pytest

if "sounddevice" not in sys.modules:          # no audio device needed for these tests
    sys.modules["sounddevice"] = types.SimpleNamespace(OutputStream=object)

from core import tts  # noqa: E402


RATE = 24_000


def _tone(ms):
    t = np.arange(int(RATE * ms / 1000)) / RATE
    return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def _silence(ms):
    return np.zeros(int(RATE * ms / 1000), dtype=np.float32)


def test_default_speed_is_relaxed():
    assert 1.0 <= tts.DEFAULT_SPEECH_SPEED <= 1.1


def test_pause_after_sentence_is_longer_than_after_comma():
    assert tts.kokoro_tail_ms("All done.") > tts.kokoro_tail_ms("Sure,")
    assert tts.kokoro_tail_ms("Ready?") >= tts.kokoro_tail_ms("Ready.")
    assert tts.kokoro_tail_ms("Sure, here is") == tts.KOKORO_TAIL_MS_DEFAULT
    assert tts.kokoro_tail_ms('He said "done."') == tts.kokoro_tail_ms("done.")


def test_shape_pauses_trims_lead_caps_inner_and_sets_tail():
    raw = np.concatenate([_silence(400), _tone(300), _silence(1500), _tone(300), _silence(900)])
    out = tts._shape_pauses(raw, RATE, "That's it.")
    lead = np.argmax(np.abs(out) > 1e-3)
    assert lead <= RATE * (tts.KOKORO_LEAD_MS + 15) / 1000
    tail_ms = tts.kokoro_tail_ms("That's it.")
    expected = (tts.KOKORO_LEAD_MS + 300 + tts.KOKORO_MAX_INNER_PAUSE_MS + 300 + tail_ms)
    assert abs(len(out) / RATE * 1000 - expected) < 40
    assert np.all(out[-int(RATE * tail_ms / 1000):] == 0)


def test_shape_pauses_of_pure_silence_is_empty():
    assert tts._shape_pauses(_silence(500), RATE, "...").size == 0


def test_broken_torch_gives_clear_message(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "torch":
            raise OSError("[WinError 126] The specified module could not be found. "
                          "Error loading \"c10.dll\" or one of its dependencies.")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    problem = tts.torch_problem()
    assert "c10.dll" in problem and "vc_redist" in problem

    monkeypatch.setattr(tts.KokoroOnnxEngine, "configured", staticmethod(lambda: False))
    built = []
    monkeypatch.setattr(tts, "KokoroTTSEngine", lambda **k: built.append(k))
    with pytest.raises(RuntimeError, match="PyTorch cannot load"):
        tts.create_tts_player({"tts_engine": "kokoro"})
    assert built == []


def test_kokoro_is_the_default_engine(tmp_path, monkeypatch):
    from core import settings_store as ss
    monkeypatch.setattr(ss, "API_FILE", tmp_path / "api_keys.json")
    assert ss.load_providers()["tts_engine"] == "kokoro"
