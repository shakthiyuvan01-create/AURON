from core import voice_defaults as vd


def test_kokoro_uses_a_male_voice():
    assert vd.kokoro_voice(None) == "am_michael"
    assert vd.kokoro_voice("af_heart") == "am_michael"
    assert vd.kokoro_voice("bf_emma") == "am_michael"
    assert vd.kokoro_voice("bm_george") == "bm_george"
    assert vd.kokoro_voice("AM_FENRIR") == "am_fenrir"


def test_gemini_uses_a_male_voice():
    assert vd.gemini_voice(None) == "Charon"
    assert vd.gemini_voice("Aoede") == "Charon"
    assert vd.gemini_voice("Kore") == "Charon"
    assert vd.gemini_voice("puck") == "Puck"


def test_settings_offer_only_male_gemini_voices():
    from core import config_manager
    assert config_manager.DEFAULT_VOICE == "Charon"
    assert all(v in vd.GEMINI_MALE_VOICES for v in config_manager.AVAILABLE_VOICES)


def test_old_default_style_becomes_the_jarvis_style():
    from core import voice_defaults as vd
    old = vd._OLD_DEFAULT_STYLES[0]
    assert vd.gemini_style(old) == vd.GEMINI_STYLE
    assert vd.gemini_style("") == vd.GEMINI_STYLE
    assert vd.gemini_style("Speak like a pirate.") == "Speak like a pirate."
    assert vd.EDGE_VOICE.endswith("Neural") and "Ryan" in vd.EDGE_VOICE
