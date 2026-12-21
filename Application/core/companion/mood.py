"""Reads the user's mood from one thing they said.

Deliberately simple and local: a few cue phrases per mood, scored. It runs on
every utterance, so it must cost nothing and never call a model. It returns
None for ordinary requests ("open chrome"), which is most of them: a mood is
only recorded when the user actually showed one.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

# Each mood: cue patterns (regex, word-bounded where it matters).
_CUES: dict[str, tuple[str, ...]] = {
    "frustrated": (
        r"\bugh+\b", r"\bargh+\b", r"\bdamn\b", r"\bwtf\b", r"\bffs\b",
        r"\bnot working\b", r"\bdoesn'?t work\b", r"\bstill (?:broken|failing|not)\b",
        r"\bwhy (?:won'?t|doesn'?t|is it|does it) ", r"\bkeeps? (?:failing|crashing|breaking)\b",
        r"\bso annoying\b", r"\bi hate (?:this|it)\b", r"\bfed up\b", r"\bsick of\b",
        r"\bagain\?!", r"\bbroken again\b",
    ),
    "stressed": (
        r"\bdeadline\b", r"\bstressed\b", r"\bpressure\b", r"\brunning out of time\b",
        r"\bno time\b", r"\burgent(?:ly)?\b", r"\basap\b", r"\bpanic", r"\boverwhelmed\b",
        r"\bdue (?:today|tonight|tomorrow)\b",
    ),
    "tired": (
        r"\btired\b", r"\bexhausted\b", r"\bsleepy\b", r"\blong day\b", r"\bcan'?t think\b",
        r"\bdrained\b", r"\bburn(?:ed|t) out\b", r"\bneed (?:some )?sleep\b",
    ),
    "down": (
        r"\bsad\b", r"\blonely\b", r"\bbad day\b", r"\bfeeling down\b", r"\bupset\b",
        r"\bdepressed\b", r"\bmiserable\b", r"\bgave up\b", r"\bnothing works\b",
    ),
    "happy": (
        r"\bawesome\b", r"\bit works\b", r"\bit worked\b", r"\bfinally\b", r"\blove (?:it|this)\b",
        r"\bperfect\b", r"\bnailed it\b", r"\bwe did it\b", r"\bso good\b", r"\bamazing\b",
        r"\bhaha+\b", r"\blol\b", r"\bgreat news\b", r"\bexcited\b", r"\bwoo+\b", r"\byess+\b",
    ),
}
_COMPILED = {mood: [re.compile(p, re.IGNORECASE) for p in pats] for mood, pats in _CUES.items()}

# Gentle negations that flip a happy cue ("not perfect", "not great").
_NEGATED = re.compile(r"\b(?:not|isn'?t|wasn'?t|never)\s+(?:\w+\s+)?$", re.IGNORECASE)

MOODS = tuple(_CUES) + ("neutral",)


def detect_mood(text: str) -> Optional[Tuple[str, str]]:
    """(mood, the phrase that showed it), or None when nothing stood out."""
    if not text or len(text) > 2000:
        return None
    best: tuple[int, str, str] | None = None
    for mood, patterns in _COMPILED.items():
        score, cue = 0, ""
        for pat in patterns:
            m = pat.search(text)
            if not m:
                continue
            if mood == "happy" and _NEGATED.search(text[:m.start()]):
                continue
            score += 1
            cue = cue or m.group(0).strip()
        if score and (best is None or score > best[0]):
            best = (score, mood, cue)
    # Shouting with several "!" or "?!" reads as frustration when nothing else matched.
    if best is None and re.search(r"[!?]{3,}", text) and not re.search(r"\b(?:yay|yes|wow)\b", text, re.I):
        return ("frustrated", text.strip()[-12:])
    return (best[1], best[2]) if best else None
