"""Turn what was said into memories, without a model call.

Runs on every exchange, so it is plain pattern matching: fast, private and
predictable. It picks out

* facts the user states about themselves and their things ("my laptop has no GPU"),
* preferences ("I prefer short answers", "my favourite editor is VS Code"),
* projects ("I'm building a phone remote for AURON"),
* people ("my brother is called Arun"),
* lessons, from either side ("Kokoro crashed because onnxruntime-gpu needs CUDA"),
* explicit requests ("remember that the router password is on the fridge").

When a sentence carries a reason ("..., so ..."; "... because ..."), the reason
is also kept as its own fact, linked to the whole statement, which is how
"no GPU" ends up attached to "so the voice should run on the CPU".
The chat model can store anything subtler itself through the ``neural_memory`` tool.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Candidate:
    kind: str
    text: str
    importance: float = 0.5
    # (relation, Candidate): this candidate --relation--> other, e.g. ("explained_by", cause)
    links: list[tuple[str, "Candidate"]] = field(default_factory=list)


_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_QUESTION_START = re.compile(
    r"^(?:what|who|why|how|when|where|which|can|could|would|should|will|do|does|did|is|are|am|"
    r"shall|may|have|has)\b", re.I)
_HYPOTHETICAL = re.compile(r"\b(?:if|maybe|perhaps|i wonder|imagine|suppose|what if)\b", re.I)

_REMEMBER = re.compile(r"\b(?:please\s+)?(?:remember|note|keep in mind|don't forget)\s+(?:that\s+)?(.+)", re.I)
_PREFERENCE = re.compile(
    r"\bI\s+(?:really\s+|absolutely\s+|kind of\s+|do\s+)?"
    r"(love|like|prefer|enjoy|hate|dislike|don't like|do not like|can't stand|cannot stand)\s+(.+)", re.I)
_FAVOURITE = re.compile(r"\bmy\s+(?:all[- ]time\s+)?favou?rite\s+([a-z ]{2,30}?)\s+(?:is|are)\s+(.+)", re.I)
_PROJECT = re.compile(
    r"\bI(?:'m| am)\s+(?:currently\s+|now\s+)?(?:working on|building|making|developing|writing|designing)\s+(.+)", re.I)
_PERSON = re.compile(
    r"\b[Mm]y\s+(brother|sister|friend|best friend|mom|mother|dad|father|wife|husband|partner|boss|manager|"
    r"colleague|teacher|girlfriend|boyfriend|son|daughter|cousin|uncle|aunt|grandma|grandpa|roommate)"
    r"(?:'s name)?\s+(?:is called|is named|is|named)\s+([A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?)(.*)")
_POSSESSION = re.compile(
    r"\bmy\s+([a-z0-9][a-z0-9 \-]{1,30}?)\s+"
    r"(is|are|was|has|have|had|doesn't have|does not have|has no|have no|runs|uses|can't|cannot|won't|only has)\s+(.+)",
    re.I)
_SELF = re.compile(
    r"\bI\s+(?:(?:'m|am)\s+(?:a|an|from|based in|studying|learning)|have|own|use|work at|work for|work as|"
    r"live in|study|don't have|do not have|only have|can't use|never use|always use|usually)\b(.*)", re.I)
_LESSON = re.compile(
    r"\b(?:failed|fails|didn't work|did not work|doesn't work|does not work|crashed|broke|errored|"
    r"won't (?:run|start|load|install)|couldn't|the fix (?:was|is)|fixed (?:it|this|that) by|turned out|"
    r"the problem (?:was|is)|the issue (?:was|is)|root cause)\b", re.I)
_CAUSE = re.compile(r"\s*(?:,\s*)?\b(so|which means|that's why|because|since|due to)\b\s+", re.I)

_THIRD_PERSON = {
    "love": "loves", "like": "likes", "prefer": "prefers", "enjoy": "enjoys", "hate": "hates",
    "dislike": "dislikes", "don't like": "doesn't like", "do not like": "doesn't like",
    "can't stand": "can't stand", "cannot stand": "can't stand",
}
_VERB_FIX = [
    (r"\bI am\b|\bI'm\b", "{n} is"), (r"\bI was\b", "{n} was"), (r"\bI have\b|\bI've\b", "{n} has"),
    (r"\bI don't\b|\bI do not\b", "{n} doesn't"), (r"\bI can't\b|\bI cannot\b", "{n} can't"),
    (r"\bI won't\b", "{n} won't"), (r"\bI'll\b|\bI will\b", "{n} will"), (r"\bI'd\b", "{n} would"),
    (r"\bI only have\b", "{n} only has"), (r"\bI usually\b", "{n} usually"),
    (r"\bI always\b", "{n} always"), (r"\bI never\b", "{n} never"),
    (r"\bI (own|use|study|live|work|need|want|go|play|watch|read|speak|run|code|write|build)\b",
     lambda m, n: f"{n} {m.group(1)}{'es' if m.group(1).endswith(('o', 'ch', 'sh')) else 's'}"),
    (r"\bmyself\b", "themselves"), (r"\bmy\b", "{n}'s"), (r"\bmine\b", "{n}'s"),
    (r"\bme\b", "{n}"), (r"\bI\b", "{n}"),
]
_TRIVIAL = re.compile(
    r"^(?:hi|hello|hey|thanks|thank you|ok|okay|cool|nice|great|yes|no|yeah|yep|nope|sure|bye|"
    r"good (?:morning|night|evening|afternoon)|stop|wait|never mind|go on|continue)\b[\s.!]*$", re.I)


def third_person(text: str, name: str = "", cap: bool = True) -> str:
    """'my laptop has no GPU' -> 'Kedasu's laptop has no GPU'."""
    n = name or "The user"
    out = text
    for pattern, repl in _VERB_FIX:
        if callable(repl):
            out = re.sub(pattern, lambda m, r=repl: r(m, n), out, flags=re.I)
        else:
            out = re.sub(pattern, repl.format(n=n), out, flags=re.I)
    return _tidy(out, cap)


def _tidy(text: str, cap: bool = True) -> str:
    text = re.sub(r"\s+", " ", text).strip(" ,;:-")
    text = re.sub(r"[.!]+$", "", text).strip()
    if cap and text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text or "") if s and s.strip()]


def is_trivial(text: str) -> bool:
    text = (text or "").strip()
    return not text or bool(_TRIVIAL.match(text)) or len(re.findall(r"\w+", text)) < 3


def _is_question(sentence: str) -> bool:
    return sentence.rstrip().endswith("?") or bool(_QUESTION_START.match(sentence))


def from_auron(text: str, name: str = "", cap: bool = True) -> str:
    """AURON's own words, made to stand alone: 'I' is AURON, 'you' is the user."""
    n = name or "the user"
    out = re.sub(r"\byour\b", f"{n}'s", text, flags=re.I)
    out = re.sub(r"\byou(?:'re| are)\b", f"{n} is", out, flags=re.I)
    out = re.sub(r"\byou\b", n, out, flags=re.I)
    out = re.sub(r"\bI(?:'ve| have)\b", "AURON has", out)
    out = re.sub(r"\bI(?:'m| am)\b", "AURON is", out)
    out = re.sub(r"\bI\b", "AURON", out)
    out = re.sub(r"\bmy\b", "AURON's", out, flags=re.I)
    return _tidy(out, cap)


def _with_reason(kind: str, sentence: str, name: str, importance: float,
                 convert=third_person) -> Candidate:
    """A candidate for ``sentence``; a 'so'/'because' clause becomes a linked second memory."""
    parts = _CAUSE.split(sentence, maxsplit=1)
    if len(parts) == 3:
        head, connective, tail = parts
        head, tail = convert(head, name), convert(tail, name, cap=False)
        if len(head) > 8 and len(tail) > 8:
            main = Candidate(kind, f"{head} {connective.lower()} {tail}", importance)
            # "A because B, so C": the reason is B alone.
            cause = head if connective.lower() in ("so", "which means", "that's why") \
                else _CAUSE.split(tail, maxsplit=1)[0]
            cause = Candidate("fact", _tidy(cause), importance)
            main.links.append(("explained_by", cause))
            return main
    return Candidate(kind, convert(sentence, name), importance)


def from_user(text: str, name: str = "") -> list[Candidate]:
    """Memories worth keeping from one thing the user said."""
    out: list[Candidate] = []
    for sentence in sentences(text):
        if len(sentence) > 320 or len(sentence) < 8:
            continue
        explicit = _REMEMBER.search(sentence)
        if explicit:
            out.append(_with_reason("fact", explicit.group(1), name, 0.9))
            continue
        if _is_question(sentence) or _HYPOTHETICAL.search(sentence):
            continue
        n = name or "The user"
        if m := _FAVOURITE.search(sentence):
            out.append(Candidate("preference", _tidy(f"{n}'s favourite {m.group(1)} is {third_person(m.group(2), name, cap=False)}"), 0.7))
        elif m := _PREFERENCE.search(sentence):
            verb = _THIRD_PERSON[m.group(1).lower()]
            out.append(Candidate("preference", _tidy(f"{n} {verb} {third_person(m.group(2), name, cap=False)}"), 0.7))
        elif m := _PROJECT.search(sentence):
            out.append(_with_reason("project", f"{n} is working on {m.group(1)}", name, 0.7))
        elif m := _PERSON.search(sentence):
            rest = m.group(3).strip(" ,.")
            text_ = f"{n}'s {m.group(1).lower()} is {m.group(2)}" + (f", {third_person(rest, name, cap=False)}" if rest else "")
            out.append(Candidate("person", _tidy(text_), 0.7))
        elif _LESSON.search(sentence):
            out.append(_with_reason("lesson", sentence, name, 0.75))
        elif _POSSESSION.search(sentence) or _SELF.search(sentence):
            out.append(_with_reason("fact", sentence, name, 0.6))
    return out


def from_reply(text: str, name: str = "") -> list[Candidate]:
    """Lessons from AURON's own reply ("it failed because ..."), never its small talk."""
    out = []
    for sentence in sentences(text):
        if 20 <= len(sentence) <= 320 and _LESSON.search(sentence) and not _is_question(sentence):
            out.append(_with_reason("lesson", sentence, name, 0.7, convert=from_auron))
    return out[:2]


def exchange_text(user: str, reply: str, name: str = "") -> str:
    """One compact line for a whole exchange, the unit of episodic memory."""
    def clip(s: str, n: int) -> str:
        s = re.sub(r"\s+", " ", s or "").strip()
        return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "..."
    return f"{name or 'User'} said: {clip(user, 280)} | AURON replied: {clip(reply, 360)}"
