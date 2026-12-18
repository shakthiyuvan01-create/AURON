"""
core/voice_defaults.py: the voices AURON speaks with.

AURON uses male voices only:
  * Kokoro (offline):  am_michael, a warm American male voice.
  * Gemini (online):   Charon, a calm, clear male voice. The live conversation
                       voice already used Charon, so both now sound alike.

A setting that still names a female voice (for example an older config with
af_heart or Aoede) is replaced with the male default, so nobody has to edit
api_keys.json by hand after updating.
"""
from __future__ import annotations

KOKORO_VOICE = "am_michael"
GEMINI_VOICE = "Charon"
# Online fallback (Edge): a British male neural voice, calm and polished.
EDGE_VOICE = "en-GB-RyanNeural"
# Last-resort Windows voices, best first (the Windows default, Zira, is female).
SAPI_MALE_VOICES = ("George", "Ryan", "David", "Mark", "Guy", "Ravi")

# How Gemini should deliver AURON's replies: a composed, JARVIS-like male voice.
GEMINI_STYLE = (
    "A calm, confident, refined male voice with a deep, warm tone, like a polished "
    "British AI butler. Clear diction and a measured pace, with a hint of dry wit. "
    "Friendly and attentive, sincere on serious topics, quietly pleased by good news. "
    "Natural pauses, never rushed, never theatrical."
)
# Earlier default style text. A setting that still holds it gets GEMINI_STYLE.
_OLD_DEFAULT_STYLES = (
    "Natural, warm, emotionally expressive conversation. Let the emotion fit the meaning; be friendly and engaging by default, gently enthusiastic for good news, and sincere and empathetic for sensitive topics. Use natural pauses, varied pitch and emphasis, and avoid theatrical overacting.",
)

# Gemini's prebuilt male voices.
GEMINI_MALE_VOICES = (
    "Charon", "Puck", "Fenrir", "Orus", "Iapetus", "Algenib", "Alnilam",
    "Rasalgethi", "Sadaltager", "Schedar", "Umbriel", "Enceladus",
    "Achird", "Zubenelgenubi",
)


def is_male_kokoro_voice(voice: str) -> bool:
    """Kokoro names voices <language><gender>_<name>: am_michael is male, af_heart female."""
    v = (voice or "").strip().lower()
    return len(v) > 3 and v[1] == "m" and v[2] == "_"


def kokoro_voice(voice: str | None = None) -> str:
    """The Kokoro voice to use: the given one when it is male, otherwise am_michael."""
    v = (voice or "").strip().lower()
    return v if is_male_kokoro_voice(v) else KOKORO_VOICE


def gemini_style(style: str | None = None) -> str:
    """The Gemini delivery style: the user's own text, or GEMINI_STYLE."""
    s = (style or "").strip()
    return GEMINI_STYLE if not s or s in _OLD_DEFAULT_STYLES else s


def gemini_voice(voice: str | None = None) -> str:
    """The Gemini voice to use: the given one when it is male, otherwise Charon."""
    v = (voice or "").strip().lower()
    for name in GEMINI_MALE_VOICES:
        if name.lower() == v:
            return name
    return GEMINI_VOICE
