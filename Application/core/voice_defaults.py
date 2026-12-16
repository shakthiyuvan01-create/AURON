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


def gemini_voice(voice: str | None = None) -> str:
    """The Gemini voice to use: the given one when it is male, otherwise Charon."""
    v = (voice or "").strip().lower()
    for name in GEMINI_MALE_VOICES:
        if name.lower() == v:
            return name
    return GEMINI_VOICE
