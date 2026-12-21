"""Makes AURON's replies sound spoken, and fits the delivery to the moment.

Two jobs, both cheap and local:

1. speakable(text): models write like documents ("I am unable to", "It is
   done"). Read aloud that sounds stiff. Contractions are how people talk, and
   TTS voices put far more natural rhythm on "it's done" than "it is done".

2. tone_of(text, mood): reads what a reply is (bad news, a win, banter, an
   explanation) and the user's mood, and picks a delivery: a small speed
   change for the local voices (Kokoro, Edge) and a style line for Gemini's
   expressive voice. Changes are deliberately small (a few percent): enough to
   stop the monotone, never enough to sound like a different voice.
"""
from __future__ import annotations

import re
from typing import Optional

# (pattern, replacement). Case of the first letter is kept.
# A positive contraction is only right before another word: "I know what it is."
# must not become "what it's." Negations ("do not" -> "don't") work anywhere.
_NEXT_WORD = r"(?=\s+[A-Za-z])"
_CONTRACTIONS = tuple((p + _NEXT_WORD, r) for p, r in (
    (r"\bI am", "I'm"), (r"\bI will", "I'll"), (r"\bI would", "I'd"),
    (r"\bI have(?= (?:been|done|got|found|made|checked|opened|set|saved|added|fixed|started|finished|run|sent|seen|looked|noticed))", "I've"),
    (r"\byou are", "you're"), (r"\byou will", "you'll"),
    (r"\byou have(?= (?:been|got|done|made))", "you've"),
    (r"\bwe are", "we're"), (r"\bwe will", "we'll"), (r"\bthey are", "they're"),
    (r"\bit is", "it's"), (r"\bthat is", "that's"), (r"\bthere is", "there's"),
    (r"\bhere is", "here's"), (r"\bwhat is", "what's"), (r"\blet us", "let's"),
)) + (
    (r"\bdo not\b", "don't"), (r"\bdoes not\b", "doesn't"), (r"\bdid not\b", "didn't"),
    (r"\bis not\b", "isn't"), (r"\bare not\b", "aren't"), (r"\bwas not\b", "wasn't"),
    (r"\bwere not\b", "weren't"), (r"\bhave not\b", "haven't"), (r"\bhas not\b", "hasn't"),
    (r"\bcannot\b", "can't"), (r"\bcan not\b", "can't"), (r"\bwill not\b", "won't"),
    (r"\bwould not\b", "wouldn't"), (r"\bshould not\b", "shouldn't"), (r"\bcould not\b", "couldn't"),
)
_COMPILED = [(re.compile(p, re.IGNORECASE), r) for p, r in _CONTRACTIONS]

# Stiff assistant phrases that a friend would never say out loud.
_STIFF = (
    (re.compile(r"\bAs an AI(?: language model| assistant)?,?\s*", re.I), ""),
    (re.compile(r"\bI am unable to\b", re.I), "I can't"),
    (re.compile(r"\bI apologi[sz]e for the inconvenience\.?\s*", re.I), "Sorry about that. "),
    (re.compile(r"\bPlease note that\s+", re.I), ""),
    (re.compile(r"\bCertainly!\s*", re.I), ""),
)


def _keep_case(original: str, replacement: str) -> str:
    if original[:1].isupper() and replacement[:1].islower():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def speakable(text: str) -> str:
    """Text rewritten the way a person would say it. Code and paths are left alone."""
    if not text or "```" in text:
        return text
    out = text
    for pat, repl in _STIFF:
        out = pat.sub(repl, out)
    for pat, repl in _COMPILED:
        out = pat.sub(lambda m, r=repl: _keep_case(m.group(0), r), out)
    out = re.sub(r"\s{2,}", " ", out).strip()
    if out and out[0].islower() and text[:1].isupper():
        out = out[0].upper() + out[1:]
    return out


# ── delivery ────────────────────────────────────────────────────────────────

_BAD_NEWS = re.compile(r"\b(?:failed|failing|error|broke|broken|crash(?:ed)?|couldn'?t|can'?t|"
                       r"didn'?t work|not working|sorry|unfortunately|problem|issue|warning|"
                       r"timed out|missing)\b", re.I)
_GOOD_NEWS = re.compile(r"\b(?:done|works|worked|passed|success(?:ful(?:ly)?)?|fixed|ready|"
                        r"nice|great|perfect|nailed|all green|shipped|deployed|congrat)\w*\b", re.I)
_PLAYFUL = re.compile(r"(?:\bhaha\b|\blol\b|;\)|\bof course\b.*\bsir\b|\bnaturally\b|\bas always\b)", re.I)

TONES = ("serious", "gentle", "upbeat", "playful", "neutral")

# Speed multipliers on top of the user's speech speed setting.
_SPEED = {"serious": 0.95, "gentle": 0.92, "upbeat": 1.04, "playful": 1.03, "neutral": 1.0}

_GEMINI_DELIVERY = {
    "serious": "This is a problem report: steady, focused and reassuring, a little slower, no cheerfulness.",
    "gentle": "The listener is tired or having a rough time: softer, warmer and unhurried.",
    "upbeat": "Good news: let real warmth and a hint of a smile come through, without overdoing it.",
    "playful": "A light moment: relaxed, with a subtle smile and dry wit in the voice.",
    "neutral": "",
}


def tone_of(text: str, mood: Optional[str] = None) -> str:
    """How this reply should be delivered, given the user's current mood."""
    text = text or ""
    if mood in ("down", "tired"):
        return "gentle"
    bad = len(_BAD_NEWS.findall(text))
    good = len(_GOOD_NEWS.findall(text))
    if bad > good:
        return "serious"
    if mood in ("frustrated", "stressed"):
        # Calm and steady, even for good news: don't bounce at a stressed person.
        return "serious" if bad else "neutral"
    if _PLAYFUL.search(text):
        return "playful"
    if good:
        return "upbeat"
    return "neutral"


def speed_factor(tone: str) -> float:
    return _SPEED.get(tone, 1.0)


def gemini_delivery(tone: str) -> str:
    return _GEMINI_DELIVERY.get(tone, "")
