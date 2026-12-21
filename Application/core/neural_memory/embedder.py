"""Text embeddings for Neural Memory, on the CPU.

Two engines, best first:

* ``bge`` - BAAI/bge-small-en-v1.5 through fastembed (ONNX Runtime, already
  installed for the Kokoro voice). 384 numbers per text, about 67 MB on disk,
  a few milliseconds per sentence on a laptop CPU, no GPU needed. The model is
  downloaded once into ``core/data/models`` and then runs offline.
* ``hash`` - feature hashing of words, word pairs and letter groups. No model
  and no download, so memory works from the first second and on machines where
  fastembed is missing. It matches wording, not meaning, so it is only the
  fallback.

Every memory keeps a ``hash`` vector, and a ``bge`` vector once that model has
loaded, so search never stops working while the model downloads.
"""
from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path

import numpy as np

BGE_MODEL = "BAAI/bge-small-en-v1.5"
HASH_DIM = 512

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_STOP = frozenset(
    "a an the is are was were be been am do does did to of in on for with at by "
    "from as and or but if so it its this that these those i me my we our you your "
    "he she they them his her their what which who whom how when where why can could "
    "would should will just very really about into than then there here not no yes "
    "please hey ok okay".split()
)


def _stem(word: str) -> str:
    """A light suffix trim so 'failed', 'failing' and 'fails' share a feature."""
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _bucket(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    return value % HASH_DIM, (1.0 if (value >> 63) & 1 else -1.0)


def hash_embed(text: str) -> np.ndarray:
    """Deterministic 512-number vector for ``text`` (unit length, or all zeros)."""
    vec = np.zeros(HASH_DIM, dtype=np.float32)
    words = [_stem(w) for w in _WORD.findall((text or "").lower()) if w not in _STOP]
    features: list[tuple[str, float]] = []
    for word in words:
        features.append(("w:" + word, 1.0))
        padded = f"<{word}>"
        for i in range(len(padded) - 3):
            features.append(("c:" + padded[i:i + 4], 0.35))
    for a, b in zip(words, words[1:]):
        features.append((f"p:{a} {b}", 0.6))
    for feature, weight in features:
        index, sign = _bucket(feature)
        vec[index] += sign * weight
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm else vec


class Embedder:
    """Loads the bge model in the background and embeds with the best engine ready."""

    def __init__(self, cache_dir: Path | None = None, use_model: bool = True):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.use_model = use_model
        self._model = None
        self._lock = threading.Lock()
        self._loading = False
        self.error: str = ""
        self.ready = threading.Event()   # set once loading finished, whether or not it worked

    # -- model ---------------------------------------------------------------
    def start_loading(self, on_ready=None) -> None:
        """Load (and on first use download) the bge model on a background thread."""
        if not self.use_model:
            self.ready.set()
            return
        with self._lock:
            if self._loading or self._model is not None:
                return
            self._loading = True

        def _load():
            try:
                from fastembed import TextEmbedding
                kwargs = {"threads": 2}
                if self.cache_dir:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    kwargs["cache_dir"] = str(self.cache_dir)
                model = TextEmbedding(BGE_MODEL, **kwargs)
                list(model.embed(["warm up"]))
                self._model = model
                print(f"[NeuralMemory] Embedding model ready ({BGE_MODEL}, CPU).")
            except Exception as exc:  # missing package, no network on first run...
                self.error = str(exc)
                print(f"[NeuralMemory] Using the built-in word matcher; model unavailable: {exc}")
            finally:
                self._loading = False
                self.ready.set()
            if self._model is not None and on_ready:
                try:
                    on_ready()
                except Exception as exc:
                    print(f"[NeuralMemory] re-embed after model load failed: {exc}")

        threading.Thread(target=_load, name="neural-memory-embedder", daemon=True).start()

    @property
    def best(self) -> str:
        return "bge" if self._model is not None else "hash"

    def embed(self, texts: list[str], engine: str | None = None) -> np.ndarray:
        """Unit vectors for ``texts`` from ``engine`` (default: the best one ready)."""
        engine = engine or self.best
        if engine == "bge":
            if self._model is None:
                raise RuntimeError("embedding model not loaded")
            with self._lock:   # ONNX sessions are not guaranteed thread safe
                vectors = np.asarray(list(self._model.embed(list(texts))), dtype=np.float32)
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            return vectors / norms
        return np.stack([hash_embed(t) for t in texts]) if texts else np.zeros((0, HASH_DIM), np.float32)

    def embed_query(self, text: str, engine: str | None = None) -> np.ndarray:
        engine = engine or self.best
        if engine == "bge":
            # bge v1.5 retrieves best when short queries carry this instruction.
            text = "Represent this sentence for searching relevant passages: " + text
        return self.embed([text], engine)[0]


# How similar a memory must be to count as relevant, per engine. bge scores sit
# higher overall; the hash matcher only scores shared words.
MIN_SCORE = {"bge": 0.58, "hash": 0.2}
# Two memories this close are the same memory said twice.
DUPLICATE_SCORE = {"bge": 0.93, "hash": 0.86}
# New memories get a "related" link to old ones at least this close.
RELATED_SCORE = {"bge": 0.72, "hash": 0.45}
