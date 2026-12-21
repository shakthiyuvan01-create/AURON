"""
core/tts.py: AURON's speech output (Microsoft Store edition).

Voices
  * Edge      Microsoft neural voices over the internet, no key needed
  * Kokoro    offline neural voice (ONNX Runtime first, PyTorch otherwise)
  * ElevenLabs, Fish Audio   cloud voices with the user's own API key

Playback rules
  * Every request carries a stop token. stop_playback() advances the token,
    so anything asked for earlier is refused or cut off, even audio that is
    still being synthesised.
  * pause_playback() / resume_playback() hold the voice while the user talks
    over AURON (barge-in) without losing words.
  * Only the thread that plays a sound touches its PortAudio stream: stopping
    a stream from another thread can crash the process on Windows.
"""
from __future__ import annotations

import asyncio
import os
import queue as _queue
import re
import threading
import time
from collections import deque
from typing import Callable, Iterable, Optional

import numpy as np
import sounddevice as sd

from core.voice_defaults import KOKORO_VOICE, kokoro_voice

os.environ.setdefault("USE_TF", "0")                  # keep TensorFlow out of transformers
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


# ---------------------------------------------------------------------------
# Loudness hook (the HUD orb follows AURON's voice)
# ---------------------------------------------------------------------------

_level_listener: Optional[Callable[[float], None]] = None


def set_level_hook(hook: Optional[Callable[[float], None]]) -> None:
    """Call `hook(level)` with AURON's speech loudness, 0..1, while she talks."""
    global _level_listener
    _level_listener = hook


def _level(value: float) -> None:
    listener = _level_listener
    if listener is not None:
        try:
            listener(value)
        except Exception:
            pass


def report_levels(samples, sample_rate: int) -> None:
    """No-op kept for old callers; play() reports levels itself."""


# ---------------------------------------------------------------------------
# Stop tokens, pause and shutdown
# ---------------------------------------------------------------------------

class _Control:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.generation = 0
        self.closed = False
        self.running = threading.Event()      # set while sound is coming out
        self.go = threading.Event()           # cleared while paused for barge-in
        self.go.set()
        self.loudness: "deque[tuple[float, float]]" = deque(maxlen=64)
        self.per_thread = threading.local()


_ctl = _Control()
_device_lock = threading.Lock()               # one sound at a time


def current_token() -> int:
    """Token for speech requested now; hand it to use_token() in the worker thread."""
    with _ctl.lock:
        return _ctl.generation


def use_token(token: Optional[int] = None) -> int:
    """Bind a stop token to the calling thread; play() on this thread honours it."""
    value = current_token() if token is None else int(token)
    _ctl.per_thread.token = value
    return value


def thread_token() -> Optional[int]:
    return getattr(_ctl.per_thread, "token", None)


def is_stopped(token: Optional[int] = None) -> bool:
    """True after shutdown, or once stop_playback() ran after `token` was taken."""
    if token is None:
        token = thread_token()
    with _ctl.lock:
        if _ctl.closed:
            return True
        return token is not None and token != _ctl.generation


def stop_playback() -> None:
    """Cancel everything said or queued so far. Safe from any thread."""
    with _ctl.lock:
        _ctl.generation += 1
    _ctl.go.set()                              # a paused sound must wake up to notice
    _level(0.0)


def pause_playback() -> None:
    """Hold the voice where it is (the user started talking)."""
    _ctl.go.clear()
    _level(0.0)


def resume_playback() -> None:
    _ctl.go.set()


def is_paused() -> bool:
    return not _ctl.go.is_set()


def is_playing() -> bool:
    """True while sound is actually reaching the speakers."""
    return _ctl.running.is_set()


def recent_output_rms(window: float = 0.7) -> float:
    """Loudest output RMS (int16 scale) in the last `window` seconds: echo reference."""
    since = time.monotonic() - window
    values = [rms for when, rms in tuple(_ctl.loudness) if when >= since]
    return max(values) if values else 0.0


def note_output(rms: float = 3000.0) -> None:
    """Record that a voice played outside play() (e.g. Windows SAPI) is audible now."""
    _ctl.loudness.append((time.monotonic(), float(rms)))
    _level(0.55)


def shutdown(timeout: float = 1.5) -> None:
    """Silence AURON for good; later play() calls return at once."""
    with _ctl.lock:
        _ctl.closed = True
    stop_playback()
    if _device_lock.acquire(timeout=timeout):
        try:
            _out.close()
        finally:
            _device_lock.release()


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------

def _to_numpy(samples) -> np.ndarray:
    """numpy array from a numpy array, a list, or a (CPU or GPU) torch tensor."""
    if isinstance(samples, np.ndarray):
        return samples
    detach = getattr(samples, "detach", None)
    if callable(detach):
        return detach().cpu().numpy()
    return np.asarray(samples)


def _float_frames(samples) -> np.ndarray:
    """Contiguous float32 frames shaped (n, channels); int16 is scaled to -1..1."""
    arr = _to_numpy(samples)
    if arr.dtype.kind in "iu":
        arr = arr.astype(np.float32) / 32768.0
    else:
        arr = arr.astype(np.float32, copy=False)
    if arr.ndim == 1:
        arr = arr[:, None]
    return np.ascontiguousarray(arr)


def _compress_silence(arr: np.ndarray, sample_rate: int = 24_000,
                      max_silence_ms: int = 280, threshold: float = 0.01) -> np.ndarray:
    """Trim quiet ends and shorten quiet gaps inside a sentence to `max_silence_ms`."""
    arr = np.asarray(arr, dtype=np.float32).reshape(-1)
    loud = np.abs(arr) > threshold
    if not loud.any():
        return arr[:0]
    idx = np.flatnonzero(loud)
    arr = arr[idx[0]:idx[-1] + 1]
    idx = idx - idx[0]
    limit = int(sample_rate * max_silence_ms / 1000)
    gaps = np.flatnonzero(np.diff(idx) - 1 > limit)
    if gaps.size == 0:
        return arr
    keep = np.ones(arr.size, dtype=bool)
    for g in gaps:
        keep[idx[g] + 1 + limit:idx[g + 1]] = False
    return arr[keep]


def _soften_edges(arr: np.ndarray, sample_rate: int = 24_000, fade_ms: float = 8.0) -> np.ndarray:
    """Fade the first and last few ms of a sentence so joins between sentences
    don't click. Kokoro sentences can start or stop mid-waveform."""
    n = min(int(sample_rate * fade_ms / 1000), len(arr) // 4)
    if n < 2:
        return arr
    out = np.array(arr, dtype=np.float32, copy=True)
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    if out.ndim > 1:
        ramp = ramp[:, None]
    out[:n] *= ramp
    out[-n:] *= ramp[::-1]
    return out


# ---------------------------------------------------------------------------
# Output device
# ---------------------------------------------------------------------------

class _Output:
    """One reusable PortAudio stream. Opening a stream on Windows takes ~0.5 s,
    so it stays open between sentences and closes after a few idle seconds
    (which also picks up a newly plugged-in headset)."""

    IDLE_SECONDS = 8.0

    def __init__(self) -> None:
        self.stream = None
        self.key = None
        self.timer: Optional[threading.Timer] = None

    def open(self, rate: int, channels: int, device):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        key = (int(rate), int(channels), device)
        if self.stream is None or self.key != key or getattr(self.stream, "closed", False):
            self.close()
            self.stream = sd.OutputStream(samplerate=rate, channels=channels,
                                          dtype="float32", device=device)
            self.key = key
        return self.stream

    def close(self) -> None:
        stream, self.stream, self.key = self.stream, None, None
        if stream is not None:
            for step in ("abort", "close"):
                try:
                    getattr(stream, step)(ignore_errors=True)
                except Exception:
                    pass

    def close_later(self) -> None:
        if self.stream is None:
            return
        self.timer = threading.Timer(self.IDLE_SECONDS, self._idle)
        self.timer.daemon = True
        self.timer.start()

    def _idle(self) -> None:
        if _device_lock.acquire(blocking=False):
            try:
                self.close()
            finally:
                _device_lock.release()


_out = _Output()
_WRITE_SECONDS = 0.04          # block size, and the longest a stop can take


def play(samples, sample_rate: int, device=None,
         stop_event: Optional[threading.Event] = None,
         token: Optional[int] = None) -> bool:
    """Play a sound to the end (blocking). False if it was stopped first.

    Honours stop_playback() through the stop token, an optional engine
    `stop_event`, pause_playback() for barge-in, and shutdown().
    """
    if token is None:
        token = thread_token()
    if token is None:
        token = current_token()

    def cancelled() -> bool:
        return is_stopped(token) or bool(stop_event is not None and stop_event.is_set())

    if cancelled():
        return False
    frames = _float_frames(samples)
    if not len(frames):
        return True
    step = max(256, int(sample_rate * _WRITE_SECONDS))
    scale = float(np.percentile(np.abs(frames), 99)) or 1.0

    with _device_lock:
        if cancelled():
            return False
        try:
            stream = _out.open(sample_rate, frames.shape[1], device)
            stream.start()
            _ctl.running.set()
            pos = 0
            while pos < len(frames):
                if cancelled():
                    stream.abort()
                    return False
                if not _ctl.go.is_set():
                    # Paused: go quiet now, rewind past what was still buffered,
                    # and wait for resume (or a stop).
                    stream.abort()
                    _ctl.running.clear()
                    _level(0.0)
                    buffered = int(getattr(stream, "latency", 0.0) * sample_rate)
                    pos = max(0, pos - buffered - step)
                    while not _ctl.go.wait(0.05):
                        if cancelled():
                            return False
                    if cancelled():
                        return False
                    stream.start()
                    _ctl.running.set()
                block = frames[pos:pos + step]
                stream.write(block)
                rms = float(np.sqrt(np.mean(np.square(block))))
                _ctl.loudness.append((time.monotonic(), rms * 32768.0))
                _level(min(1.0, rms / (scale * 0.5)))
                pos += step
            stream.stop()                      # drain the last block
            return True
        except Exception:
            _out.close()                       # e.g. headset unplugged mid-sentence
            raise
        finally:
            _ctl.running.clear()
            _level(0.0)
            if _ctl.closed:
                _out.close()
            else:
                _out.close_later()


def play_until_stopped(samples, sample_rate: int, device=None) -> bool:
    return play(samples, sample_rate, device=device)


def _decode(audio_bytes: bytes) -> tuple[np.ndarray, int]:
    """MP3/WAV/OGG bytes -> (mono float32 samples, sample rate)."""
    import miniaudio
    sound = miniaudio.decode(audio_bytes, output_format=miniaudio.SampleFormat.FLOAT32,
                             nchannels=1)
    return np.asarray(sound.samples, dtype=np.float32), int(sound.sample_rate)


def _play_audio_bytes(audio_bytes: bytes, stop_event: Optional[threading.Event] = None) -> bool:
    if is_stopped() or (stop_event is not None and stop_event.is_set()):
        return False
    samples, rate = _decode(audio_bytes)
    return play(samples, rate, stop_event=stop_event)


def _play_queue(audio_q: "_queue.Queue", play_item: Callable, cancelled: Callable[[], bool]) -> None:
    """Play queued audio until the None sentinel. After a stop, keep draining so
    the synthesis thread (blocked on a full queue) can see the stop and exit.

    Parts already waiting are joined into one sound: every separate play()
    drains and restarts the audio stream, which left a small gap between
    sentences that made speech sound broken.
    """
    finished = False
    while not finished:
        item = audio_q.get()
        if item is None:
            return
        batch = [item]
        while True:
            try:
                more = audio_q.get_nowait()
            except _queue.Empty:
                break
            if more is None:
                finished = True
                break
            batch.append(more)
        for sound in _join_audio(batch):
            if cancelled():
                break
            play_item(sound)


def _join_audio(batch: list):
    """Join audio parts into as few sounds as possible: arrays, or (array, rate) pairs."""
    if len(batch) == 1:
        return batch
    if isinstance(batch[0], tuple):
        rate = batch[0][1]
        if all(item[1] == rate for item in batch):
            return [(np.concatenate([np.asarray(item[0]).reshape(-1) for item in batch]), rate)]
        return batch       # mixed rates: play them one by one
    return [np.concatenate([np.asarray(item).reshape(-1) for item in batch])]


# ---------------------------------------------------------------------------
# What AURON said recently: lets the microphone ignore her own voice
# ---------------------------------------------------------------------------

_spoken_log: "deque[tuple[float, str]]" = deque(maxlen=200)
_WORD = re.compile(r"[a-z0-9']+")


def note_spoken(text: str) -> None:
    """Remember text handed to a voice, so a transcript of it can be recognised as echo."""
    words = _WORD.findall(str(text or "").lower())
    if words:
        _spoken_log.append((time.monotonic(), " ".join(words)))


def is_own_echo(transcript: str, window: float = 60.0) -> bool:
    """True when a microphone transcript is just AURON's own recent speech.

    Laptop speakers feed AURON's voice back into the mic. Without this check
    a fragment such as "You bet." was taken as a new request: AURON cut her
    own reply short and then answered herself.
    """
    heard = _WORD.findall(str(transcript or "").lower())
    if not heard:
        return False
    cutoff = time.monotonic() - window
    recent = " ".join(text for at, text in tuple(_spoken_log) if at >= cutoff)
    if not recent:
        return False
    said = set(recent.split())
    found = sum(1 for word in heard if word in said)
    if len(heard) <= 3:
        # Short fragments: every word, in order, somewhere in what she said.
        return f" {' '.join(heard)} " in f" {recent} "
    return found / len(heard) >= 0.8


# ---------------------------------------------------------------------------
# Speaking rate
# ---------------------------------------------------------------------------

DEFAULT_SPEECH_SPEED = 1.2         # brisk but clear; 1.0 is each voice's own pace
MIN_SPEECH_SPEED = 0.7
MAX_SPEECH_SPEED = 1.8


def speech_speed(config: Optional[dict] = None) -> float:
    """The speaking-rate multiplier from settings (1.0 = normal, 1.2 = default)."""
    config = config or {}
    raw = config.get("speech_speed", config.get("tts_speed", DEFAULT_SPEECH_SPEED))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = DEFAULT_SPEECH_SPEED
    return max(MIN_SPEECH_SPEED, min(MAX_SPEECH_SPEED, value))


def edge_rate(speed: float) -> str:
    """Edge TTS rate string, e.g. 1.2 -> '+20%'."""
    pct = int(round((speed - 1.0) * 100))
    return f"{pct:+d}%"


def sapi_rate(speed: float) -> int:
    """Windows SAPI rate (-10..10); +10 is roughly three times normal speed."""
    return max(-10, min(10, int(round((speed - 1.0) * 10))))


# ---------------------------------------------------------------------------
# Streaming text: speak while the reply is still being written
# ---------------------------------------------------------------------------

# A sentence end may be followed by closing quotes, brackets or Markdown (**bold.**).
_HARD_END = re.compile(r"[.!?;:][\"'”’)\]*_]*(?=\s)|\n")
_COMMA = re.compile(r",(?=\s)")


class SpeechFeed:
    """Reply text that arrives in pieces (LLM token stream), cut into speakable parts.

    The first part is cut as early as it can be spoken naturally: at the
    first sentence end, at a comma after a few words, or after about
    `first_words` words. Later parts are whole sentences. The voice engines
    read parts with get(); synthesis of the opening phrase starts while the
    model is still writing the rest of the answer.

    A ``` code fence stops the feed from emitting: code is never read aloud,
    and the caller speaks a short note about it instead (see has_code).
    """

    _END = object()

    def __init__(self, first_words: int = 6, clean: Optional[Callable[[str], str]] = None,
                 stop_check: Optional[Callable[[], bool]] = None):
        self.first_words = first_words
        self._clean = clean
        self.stop_check = stop_check
        self._buf = ""
        self._q: "_queue.Queue" = _queue.Queue()
        self._lock = threading.Lock()
        self._closed = False
        self._cancelled = False
        self._emitted = 0
        self._front: "deque[str]" = deque()
        self.has_code = False
        self.streamed_final = False           # set when the final answer came through feed()
        self.spoken_any = threading.Event()   # set once the first part was handed to a voice

    # ── producer side ────────────────────────────────────────────────────
    @classmethod
    def from_parts(cls, parts) -> "SpeechFeed":
        feed = cls()
        for part in parts:
            if str(part).strip():
                feed._put(str(part).strip())
        feed.close()
        return feed

    @property
    def emitted(self) -> int:
        return self._emitted

    @property
    def closed(self) -> bool:
        return self._closed

    def feed(self, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            if self._closed or self.has_code:
                return
            self._buf += delta
            if "```" in self._buf:
                # Speak what came before the code, then hold everything else.
                self._buf = self._buf.split("```", 1)[0]
                self.has_code = True
                self._flush_locked()
                return
            self._cut_locked()

    def add(self, piece: str) -> None:
        """Queue a whole part as is (even after a code fence held the stream back)."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._put(str(piece or ""))

    def close(self) -> None:
        """No more text: speak whatever is left."""
        with self._lock:
            if self._closed:
                return
            self._flush_locked()
            self._closed = True
        self._q.put(self._END)

    def cancel(self) -> None:
        """Drop everything not yet spoken."""
        with self._lock:
            self._cancelled = True
            self._closed = True
            self._buf = ""
            self._front.clear()
        self._q.put(self._END)

    def _flush_locked(self) -> None:
        self._cut_locked()
        rest = self._buf.strip()
        self._buf = ""
        if rest:
            self._put(rest)

    def _cut_locked(self) -> None:
        while True:
            cut = self._next_cut(self._buf)
            if cut is None:
                return
            piece, self._buf = self._buf[:cut], self._buf[cut:]
            if piece.strip():
                self._put(piece.strip())

    def _next_cut(self, text: str) -> Optional[int]:
        end = _HARD_END.search(text)
        words_before = (lambda i: len(text[:i].split()))
        if self._emitted == 0:
            # Opening phrase: as short as can sound natural.
            limit = self.first_words + 6
            if end is not None and words_before(end.end()) <= limit:
                return end.end()
            comma = _COMMA.search(text)
            if comma and 3 <= words_before(comma.end()) <= limit and (
                end is None or comma.start() < end.start()
            ):
                return comma.end()
            words = list(re.finditer(r"\S+\s", text))
            # Cutting mid-sentence breaks the intonation, so only do it when
            # the sentence is long; short sentences are spoken whole.
            if len(words) >= limit:
                return words[self.first_words + 1].end()
            return None
        if end is not None:
            return end.end()
        # A very long sentence with no end yet: break at a comma so speech keeps flowing.
        if len(text.split()) >= 22:
            commas = [m for m in _COMMA.finditer(text) if words_before(m.end()) >= 10]
            if commas:
                return commas[0].end()
        return None

    def _put(self, piece: str) -> None:
        if self._clean is not None:
            try:
                piece = self._clean(piece)
            except Exception:
                pass
        piece = (piece or "").strip()
        if not piece or not re.search(r"\w", piece):
            return
        self._emitted += 1
        note_spoken(piece)
        self._q.put(piece)

    # ── consumer side ────────────────────────────────────────────────────
    def _stopped(self) -> bool:
        if self._cancelled:
            return True
        check = self.stop_check
        if check is None:
            return False
        try:
            return bool(check())
        except Exception:
            return False

    def prepend(self, parts) -> None:
        """Put parts back in front (they were taken but not spoken)."""
        with self._lock:
            for part in reversed([p for p in parts if p]):
                self._front.appendleft(part)

    def get(self, timeout: Optional[float] = None) -> Optional[str]:
        """Next part; "" if none arrived within `timeout`; None when finished or stopped."""
        with self._lock:
            if self._front:
                return self._front.popleft()
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self._stopped():
                return None
            wait = 0.05 if deadline is None else max(0.0, min(0.05, deadline - time.monotonic()))
            try:
                item = self._q.get(timeout=wait) if wait > 0 else self._q.get_nowait()
            except _queue.Empty:
                if deadline is not None and time.monotonic() >= deadline:
                    return ""
                continue
            if item is self._END:
                self._q.put(self._END)      # stay finished for later readers
                return None
            return item

    def __iter__(self):
        while True:
            piece = self.get()
            if piece is None:
                return
            yield piece

    def rest_text(self) -> str:
        """Everything not yet taken, waiting for the end of the stream."""
        return " ".join(self)


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;:])\s+")
_FIRST_COMMA = re.compile(r",\s")


def speech_chunks(text: str, first_words: int = 4) -> list[str]:
    """Cut finished text into speakable parts: a short opening, then sentences.

    Local voices render at about real time on a CPU, so the wait before the
    first sound is roughly the length of the first part. A long first
    sentence is split at an early comma, or else after `first_words` words.
    """
    parts = [p.strip() for p in _SENTENCE_SPLIT.split(str(text or "").strip()) if p.strip()]
    if not parts:
        return []
    words = parts[0].split()
    if len(words) <= first_words + 3:
        return parts
    comma = _FIRST_COMMA.search(parts[0])
    split_at = len(parts[0][:comma.start() + 1].split()) if comma else 0
    if not 1 <= split_at <= first_words + 2:
        split_at = first_words
    return [" ".join(words[:split_at]), " ".join(words[split_at:])] + parts[1:]


# ---------------------------------------------------------------------------
# Voices
# ---------------------------------------------------------------------------

def _speak_streamed(parts: Iterable[str], render: Callable[[str], list],
                    stop_event: Optional[threading.Event] = None,
                    name: str = "AURON-TTS") -> None:
    """Render parts on a worker thread and play them in order on this one.

    `render(part)` returns a list of (samples, rate) pairs. Part N+1 renders
    while part N plays, so there is no gap between sentences, and the first
    part plays while the rest of the reply is still being written.
    """
    token = thread_token()
    if token is None:
        token = use_token()

    def cancelled() -> bool:
        return is_stopped(token) or bool(stop_event is not None and stop_event.is_set())

    pending: "_queue.Queue" = _queue.Queue(maxsize=4)
    failure: list[BaseException] = []

    def worker() -> None:
        try:
            for part in parts:
                if cancelled():
                    break
                for sound in render(part):
                    if cancelled():
                        break
                    pending.put(sound)
        except BaseException as exc:          # surfaced to the caller below
            failure.append(exc)
        finally:
            pending.put(None)

    thread = threading.Thread(target=worker, daemon=True, name=name)
    thread.start()
    _play_queue(pending,
                lambda sound: play(sound[0], sound[1], stop_event=stop_event, token=token),
                cancelled)
    thread.join(timeout=2.0)
    if failure:
        raise failure[0]


class EdgeTTSEngine:
    """Microsoft Edge neural voices: free, needs internet."""

    def __init__(self, voice: str = "en-GB-RyanNeural", speed: float = DEFAULT_SPEECH_SPEED):
        self.voice = voice
        self.speed = speed

    async def _fetch(self, text: str) -> bytes:
        import edge_tts
        audio = bytearray()
        async for item in edge_tts.Communicate(text, self.voice, rate=edge_rate(self.speed)).stream():
            if item.get("type") == "audio":
                audio += item["data"]
        return bytes(audio)

    def _render(self, loop: asyncio.AbstractEventLoop, text: str) -> list:
        data = loop.run_until_complete(self._fetch(text))
        if not data:
            raise RuntimeError("Edge TTS returned no audio")   # caller falls back
        return [_decode(data)]

    def speak(self, text: str) -> None:
        if thread_token() is None:
            use_token()
        loop = asyncio.new_event_loop()
        try:
            samples, rate = self._render(loop, text)[0]
        finally:
            loop.close()
        play(samples, rate)

    def speak_stream(self, parts) -> None:
        loop = asyncio.new_event_loop()
        try:
            _speak_streamed(parts, lambda part: self._render(loop, part), name="AURON-Edge")
        finally:
            loop.close()


KOKORO_SPEED_PROBE = "Sure, here is what I found."
_KOKORO_LANGS = set("abjzsfhipre")      # first letter of a Kokoro voice name


class KokoroTTSEngine:
    """Offline Kokoro voice on PyTorch (the `kokoro` package).

    The model is fetched from Hugging Face on first use and cached. Loading
    is blocking, so create the engine on a background thread.
    """

    def __init__(self, voice: str = KOKORO_VOICE, speed: float = 1.0):
        self.voice = voice
        self.speed = speed
        self.first_audio_seconds: Optional[float] = None
        self._pipeline = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._load()

    def _load(self) -> None:
        if self._pipeline is not None:
            return
        try:
            from kokoro import KPipeline
        except Exception as exc:
            raise RuntimeError(f"Kokoro voice is not available: {exc}") from exc
        lang = (self.voice or "a")[0].lower()
        lang = lang if lang in _KOKORO_LANGS else "a"
        device = "cpu"
        try:
            import torch
            if torch.cuda.is_available():
                device = "cuda"
            else:
                try:
                    torch.set_num_threads(max(1, min(8, (os.cpu_count() or 4) - 2)))
                except RuntimeError:
                    pass
        except Exception:
            pass
        try:
            self._pipeline = KPipeline(lang_code=lang, device=device)
        except TypeError:
            self._pipeline = KPipeline(lang_code=lang)
        # Warm up so the first real reply doesn't pay for graph setup, and
        # time a short phrase so AURON knows how quick this voice is here.
        try:
            for _ in self._pipeline("hello", voice=self.voice, speed=self.speed):
                pass
            began = time.monotonic()
            for _ in self._pipeline(KOKORO_SPEED_PROBE, voice=self.voice, speed=self.speed):
                pass
            self.first_audio_seconds = time.monotonic() - began
        except Exception as exc:
            print(f"[TTS] Kokoro warm-up: {exc}")

    def _render(self, part: str) -> list:
        sounds = []
        for _, _, audio in self._pipeline(part, voice=self.voice, speed=self.speed):
            if audio is None:
                continue
            arr = _compress_silence(_to_numpy(audio))
            if arr.size:
                sounds.append((arr, 24000))
        return sounds

    def speak(self, text: str) -> None:
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        self._stop_event.clear()
        with self._lock:
            if self._pipeline is None:
                self._load()
        _speak_streamed(parts, self._render, self._stop_event, name="AURON-Kokoro")

    def stop(self) -> None:
        self._stop_event.set()


class KokoroOnnxEngine:
    """Kokoro voices on ONNX Runtime: same voices, roughly twice as fast on a CPU.

    Uses the model files located by core.kokoro_setup.onnx_paths().
    """

    _LANGS = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi",
              "i": "it", "j": "ja", "p": "pt-br", "z": "cmn"}

    @staticmethod
    def paths() -> tuple[str, str]:
        from core.kokoro_setup import onnx_paths
        model, voices = onnx_paths()
        return str(model), str(voices)

    @staticmethod
    def configured() -> bool:
        try:
            from core.kokoro_setup import onnx_ready
            return bool(onnx_ready())
        except Exception:
            return False

    def __init__(self, voice: str = KOKORO_VOICE, speed: float = 1.0):
        from kokoro_onnx import Kokoro
        self.voice = voice
        self.speed = speed
        self.lang = self._LANGS.get((voice or "a")[0].lower(), "en-us")
        self._stop_event = threading.Event()
        self._model = Kokoro(*self.paths())
        self._model.create("ready", voice=voice, speed=speed, lang=self.lang)
        began = time.monotonic()
        self._model.create(KOKORO_SPEED_PROBE, voice=voice, speed=speed, lang=self.lang)
        self.first_audio_seconds = time.monotonic() - began

    def _render(self, part: str) -> list:
        samples, rate = self._model.create(part, voice=self.voice, speed=self.speed, lang=self.lang)
        arr = _compress_silence(_to_numpy(samples), sample_rate=int(rate))
        return [(_soften_edges(arr, int(rate)), int(rate))] if arr.size else []

    def speak(self, text: str) -> None:
        self.speak_stream(speech_chunks(text))

    def speak_stream(self, parts) -> None:
        self._stop_event.clear()
        _speak_streamed(parts, self._render, self._stop_event, name="AURON-Kokoro-ONNX")

    def stop(self) -> None:
        self._stop_event.set()


class _CloudVoice:
    """A voice behind an HTTP API that returns one audio file per request."""

    def __init__(self, speed: float = DEFAULT_SPEECH_SPEED):
        self.speed = speed

    def _request(self, text: str) -> bytes:
        raise NotImplementedError

    def speak(self, text: str) -> None:
        _play_audio_bytes(self._request(text))


class ElevenLabsTTSEngine(_CloudVoice):
    def __init__(self, api_key: str, voice_id: str = "pNInz6obpgDQGcFmaJgB",
                 speed: float = DEFAULT_SPEECH_SPEED):
        super().__init__(speed)
        self.api_key = api_key
        self.voice_id = voice_id

    def _request(self, text: str) -> bytes:
        import requests
        reply = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}",
            headers={"xi-api-key": self.api_key, "Content-Type": "application/json"},
            json={"text": text, "model_id": "eleven_multilingual_v2",
                  "voice_settings": {"stability": 0.5, "similarity_boost": 0.75,
                                     "speed": min(1.2, max(0.7, self.speed))}},
            timeout=30)
        reply.raise_for_status()
        return reply.content


class FishAudioTTSEngine(_CloudVoice):
    def __init__(self, api_key: str, model_id: str, speed: float = DEFAULT_SPEECH_SPEED):
        super().__init__(speed)
        self.api_key = api_key
        self.model_id = model_id

    def _request(self, text: str) -> bytes:
        import requests
        reply = requests.post(
            "https://api.fish.audio/v1/tts",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={"text": text, "reference_id": self.model_id, "format": "mp3",
                  "normalize": True, "prosody": {"speed": round(self.speed, 2)}},
            timeout=30)
        reply.raise_for_status()
        return reply.content


class TTSPlayer:
    """Blocking speak() around any voice engine; call it from a worker thread."""

    def __init__(self, engine):
        self._engine = engine
        self._busy = threading.Event()

    @property
    def is_playing(self) -> bool:
        return self._busy.is_set()

    def speak(self, text: str, on_start: Optional[Callable] = None,
              on_done: Optional[Callable] = None) -> None:
        use_token()
        self._busy.set()
        try:
            if on_start:
                on_start()
            self._engine.speak(text)
        except Exception as exc:
            print(f"[TTS] Error: {exc}")
        finally:
            self._busy.clear()
            if on_done:
                on_done()

    def stop(self) -> None:
        stop = getattr(self._engine, "stop", None)
        if callable(stop):
            stop()
        stop_playback()
        self._busy.clear()


def create_tts_player(config: dict) -> TTSPlayer:
    """The voice chosen in Settings, wrapped in a TTSPlayer."""
    choice = str(config.get("tts_engine", "edgetts")).lower()
    speed = speech_speed(config)
    if choice == "kokoro":
        voice = kokoro_voice(config.get("tts_voice"))
        if KokoroOnnxEngine.configured():
            try:
                return TTSPlayer(KokoroOnnxEngine(voice=voice, speed=speed))
            except Exception as exc:
                print(f"[TTS] Kokoro ONNX unavailable, trying PyTorch Kokoro: {exc}")
        return TTSPlayer(KokoroTTSEngine(voice=voice, speed=speed))
    if choice == "elevenlabs":
        return TTSPlayer(ElevenLabsTTSEngine(config.get("elevenlabs_api_key", ""),
                                             config.get("tts_voice", "pNInz6obpgDQGcFmaJgB"),
                                             speed=speed))
    if choice == "fishaudio":
        return TTSPlayer(FishAudioTTSEngine(config.get("fish_audio_api_key", ""),
                                            config.get("fish_audio_model_id", ""), speed=speed))
    return TTSPlayer(EdgeTTSEngine(voice=config.get("tts_voice", "en-GB-RyanNeural"), speed=speed))


def speak_parts(engine, parts) -> None:
    """Speak an iterable of parts (or a SpeechFeed) with any engine, in order."""
    stream = getattr(engine, "speak_stream", None)
    if callable(stream):
        stream(parts)
        return
    for part in parts:
        if is_stopped():
            return
        engine.speak(part)
