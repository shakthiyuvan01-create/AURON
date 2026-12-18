"""
core/kokoro_setup.py: fetch AURON's offline Kokoro voice ahead of time.

AURON's offline voice runs Kokoro on ONNX Runtime (the kokoro-onnx package):
two files, about 350 MB, from the kokoro-onnx GitHub release, saved in
Runtime/kokoro-onnx. It works on Python 3.10 to 3.13, needs no PyTorch, no
spaCy and no Hugging Face, and speaks about twice as fast on a laptop CPU.
If the kokoro-onnx package is missing (an older install), download() installs
it first, so RETRY in setup really fixes it.

The PyTorch Kokoro path below is kept as a fallback for installs that have the
kokoro package but cannot install kokoro-onnx.

Kokoro downloads its model (about 330 MB from Hugging Face) and an English
pronunciation model (spaCy en_core_web_sm, about 13 MB) the first time it is
used. On a new PC that happened in the middle of the first reply, so the voice
stayed silent. This module does the same download up front:

  * at install time, from "Setup AURON.bat" (or by hand):
        Runtime\\.venv\\Scripts\\python.exe Application\\core\\kokoro_setup.py
  * during first-run onboarding, as a fallback, with a progress bar.

Files go to the normal Hugging Face cache, exactly where Kokoro looks for them,
so nothing else in AURON has to change. Downloads resume if interrupted.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional

REPO_ID = "hexgrad/Kokoro-82M"
MODEL_FILES = ("config.json", "kokoro-v1_0.pth")
try:
    from core.voice_defaults import KOKORO_VOICE, is_male_kokoro_voice
except ImportError:  # run directly as a script from Setup AURON.bat
    from voice_defaults import KOKORO_VOICE, is_male_kokoro_voice

# am_michael is AURON's default and the voice every fallback path uses.
# AURON speaks with male voices only, so female voices are never fetched.
DEFAULT_VOICES = (KOKORO_VOICE,)
SPACY_MODEL = "en_core_web_sm"
APPROX_TOTAL_MB = 350

# ── ONNX voice (preferred) ───────────────────────────────────────────────
ONNX_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
ONNX_MODEL = "kokoro-v1.0.onnx"
ONNX_VOICES = "voices-v1.0.bin"
ONNX_SIZES = {ONNX_MODEL: 325_532_387, ONNX_VOICES: 28_214_398}
ONNX_PACKAGE = "kokoro-onnx>=0.4"
ONNX_DIR = Path(__file__).resolve().parents[2] / "Runtime" / "kokoro-onnx"

# Only these voices are fetched by name; keeps a bad setting from building odd URLs.
_VOICE_OK = set("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass
class Progress:
    """One progress update. fraction is 0.0 to 1.0 across the whole download."""
    stage: str
    done_bytes: int = 0
    total_bytes: int = 0

    @property
    def fraction(self) -> float:
        if self.total_bytes <= 0:
            return 0.0
        return max(0.0, min(1.0, self.done_bytes / self.total_bytes))

    def text(self) -> str:
        if self.total_bytes > 0:
            return (f"{self.stage}  {self.fraction * 100:.0f}%  ·  "
                    f"{self.done_bytes / 1e6:.0f} / {self.total_bytes / 1e6:.0f} MB")
        return self.stage


ProgressFn = Callable[[Progress], None]


# ── Checks ────────────────────────────────────────────────────────────────

def onnx_installed() -> bool:
    """True when the kokoro-onnx package can be imported."""
    return importlib.util.find_spec("kokoro_onnx") is not None


def torch_kokoro_installed() -> bool:
    """True when the PyTorch kokoro package can be imported (Python 3.10 to 3.12)."""
    return importlib.util.find_spec("kokoro") is not None


def kokoro_installed() -> bool:
    """True when either Kokoro package can be imported."""
    return onnx_installed() or torch_kokoro_installed()


def can_install() -> bool:
    """True when this Python can get the offline voice (kokoro-onnx needs 3.10 to 3.13)."""
    return kokoro_installed() or (3, 10) <= sys.version_info[:2] <= (3, 13)


def onnx_paths() -> tuple[Path, Path]:
    """Model and voices files: KOKORO_ONNX_MODEL / KOKORO_ONNX_VOICES if they
    point at files, otherwise Runtime/kokoro-onnx."""
    model = os.getenv("KOKORO_ONNX_MODEL", "").strip()
    voices = os.getenv("KOKORO_ONNX_VOICES", "").strip()
    if model and voices and os.path.isfile(model) and os.path.isfile(voices):
        return Path(model), Path(voices)
    return ONNX_DIR / ONNX_MODEL, ONNX_DIR / ONNX_VOICES


def onnx_files_ready() -> bool:
    model, voices = onnx_paths()
    for path, name in ((model, ONNX_MODEL), (voices, ONNX_VOICES)):
        try:
            size = path.stat().st_size
        except OSError:
            return False
        # A custom file (from the env) may differ in size; ours must be complete.
        if path.parent == ONNX_DIR and size != ONNX_SIZES[name]:
            return False
    return True


def onnx_ready() -> bool:
    return onnx_installed() and onnx_files_ready()


def _voices(voices: Optional[Iterable[str]]) -> List[str]:
    out: List[str] = []
    for v in list(DEFAULT_VOICES) + list(voices or []):
        v = (v or "").strip().lower()
        if v and set(v) <= _VOICE_OK and is_male_kokoro_voice(v) and v not in out:
            out.append(v)
    return out


def needed_files(voices: Optional[Iterable[str]] = None) -> List[str]:
    return list(MODEL_FILES) + [f"voices/{v}.pt" for v in _voices(voices)]


def _cached(filename: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except Exception:
        return False
    try:
        path = try_to_load_from_cache(REPO_ID, filename)
    except Exception:
        return False
    return isinstance(path, str) and os.path.isfile(path)


def missing_files(voices: Optional[Iterable[str]] = None) -> List[str]:
    return [f for f in needed_files(voices) if not _cached(f)]


def spacy_ready() -> bool:
    """True when the English pronunciation model is installed, or spaCy isn't used."""
    if importlib.util.find_spec("spacy") is None:
        return True
    return importlib.util.find_spec(SPACY_MODEL) is not None


def torch_ready(voices: Optional[Iterable[str]] = None) -> bool:
    return torch_kokoro_installed() and not missing_files(voices) and spacy_ready()


def is_ready(voices: Optional[Iterable[str]] = None) -> bool:
    """True when Kokoro can speak without touching the internet."""
    return onnx_ready() or torch_ready(voices)


# ── Download ──────────────────────────────────────────────────────────────

def _blobs_dir() -> Path:
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE) / ("models--" + REPO_ID.replace("/", "--")) / "blobs"


def _partial_bytes(blobs: Path) -> int:
    """Bytes written so far to the file Hugging Face is downloading."""
    total = 0
    try:
        for p in blobs.glob("*.incomplete"):
            try:
                total += p.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def _file_size(filename: str) -> int:
    try:
        from huggingface_hub import get_hf_file_metadata, hf_hub_url
        return int(get_hf_file_metadata(hf_hub_url(REPO_ID, filename)).size or 0)
    except Exception:
        return 0


def _install_spacy_model(report: ProgressFn) -> bool:
    if spacy_ready():
        return True
    report(Progress("Installing English pronunciation model…"))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(
        [sys.executable, "-m", "spacy", "download", SPACY_MODEL],
        capture_output=True, text=True, creationflags=flags,
    )
    importlib.invalidate_caches()
    if r.returncode != 0 or not spacy_ready():
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        report(Progress(f"Pronunciation model install failed: {tail[0][:140]}"))
        return False
    return True


def _install_onnx_package(report: ProgressFn) -> bool:
    """pip install kokoro-onnx into AURON's Python (older installs lack it)."""
    if onnx_installed():
        return True
    if not can_install():
        return False
    report(Progress("Installing the offline voice engine (kokoro-onnx)…"))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
             "-q", ONNX_PACKAGE],
            capture_output=True, text=True, creationflags=flags, timeout=900,
        )
    except Exception as e:  # noqa: BLE001
        report(Progress(f"Voice engine install failed: {e}"[:180]))
        return False
    importlib.invalidate_caches()
    if r.returncode != 0 or not onnx_installed():
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        report(Progress(f"Voice engine install failed: {tail[0][:140]}"))
        return False
    return True


def _fetch(url: str, dest: Path, expected: int, on_bytes: Callable[[int], None],
           retries: int = 4) -> None:
    """Download url to dest, resuming a .part file; raises after the last retry."""
    import requests
    part = dest.with_name(dest.name + ".part")
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        have = part.stat().st_size if part.exists() else 0
        if expected and have > expected:
            part.unlink()
            have = 0
        try:
            headers = {"Range": f"bytes={have}-"} if have else {}
            with requests.get(url, headers=headers, stream=True, timeout=(15, 60)) as r:
                if have and r.status_code == 200:      # server ignored Range: start over
                    have = 0
                elif have and r.status_code == 416:    # already complete
                    pass
                else:
                    r.raise_for_status()
                if r.status_code != 416:
                    with open(part, "ab" if have else "wb") as f:
                        on_bytes(have)
                        for block in r.iter_content(1 << 20):
                            if block:
                                f.write(block)
                                have += len(block)
                                on_bytes(have)
            if expected and part.stat().st_size != expected:
                raise IOError(f"{dest.name} is incomplete "
                              f"({part.stat().st_size} of {expected} bytes)")
            os.replace(part, dest)
            return
        except Exception as e:  # noqa: BLE001 - network blip: the next try resumes
            last_err = e
            time.sleep(min(2 * attempt, 8))
    raise last_err or IOError(f"Could not download {dest.name}")


def download_onnx(on_progress: Optional[ProgressFn] = None) -> bool:
    """Fetch the ONNX voice into Runtime/kokoro-onnx. Blocking."""
    report: ProgressFn = on_progress or (lambda p: None)
    if not _install_onnx_package(report):
        return False
    if onnx_files_ready():
        report(Progress("AURON's offline voice is ready"))
        return True
    ONNX_DIR.mkdir(parents=True, exist_ok=True)
    total = sum(ONNX_SIZES.values())
    done = 0
    for name in (ONNX_VOICES, ONNX_MODEL):
        dest = ONNX_DIR / name
        if dest.is_file() and dest.stat().st_size == ONNX_SIZES[name]:
            done += ONNX_SIZES[name]
            continue
        stage = "Downloading AURON's voice" if name == ONNX_MODEL else "Downloading voices"
        base = done
        try:
            _fetch(ONNX_RELEASE + name, dest, ONNX_SIZES[name],
                   lambda n, b=base, s=stage: report(Progress(s, min(b + n, total), total)))
        except Exception as e:  # noqa: BLE001
            report(Progress(f"Voice download failed: {str(e)[:160]}"))
            return False
        done += ONNX_SIZES[name]
    report(Progress("Voice files downloaded", total, total))
    ok = onnx_ready()
    report(Progress("AURON's offline voice is ready" if ok else "Voice is not complete yet"))
    return ok


def download(on_progress: Optional[ProgressFn] = None,
             voices: Optional[Iterable[str]] = None,
             retries: int = 3) -> bool:
    """Download everything Kokoro needs. Blocking: run it on a worker thread.

    Returns True when Kokoro is ready to speak offline. Progress updates go to
    on_progress (called from this thread and a small polling thread). The ONNX
    voice is preferred; PyTorch Kokoro is used only when kokoro-onnx cannot be
    installed.
    """
    report: ProgressFn = on_progress or (lambda p: None)

    if onnx_installed() or can_install():
        if download_onnx(report):
            return True
        if not torch_kokoro_installed():
            return False
        report(Progress("Trying the older Kokoro voice instead…"))

    if not torch_kokoro_installed():
        report(Progress("The offline voice needs Python 3.10 to 3.13. "
                        "AURON will use its online voice instead."))
        return False

    try:
        from huggingface_hub import hf_hub_download
        from huggingface_hub.utils import disable_progress_bars
    except Exception as e:
        report(Progress(f"huggingface_hub is missing: {e}"))
        return False
    disable_progress_bars()
    # A leftover offline flag would make every download fail instantly.
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.pop(k, None)

    todo = missing_files(voices)
    if todo:
        report(Progress("Checking the voice download size…"))
        sizes = {f: _file_size(f) for f in todo}
        total = sum(sizes.values()) or APPROX_TOTAL_MB * 1_000_000
        done = 0
        blobs = _blobs_dir()
        current = {"stage": "Downloading AURON's voice"}
        stop = threading.Event()

        def _poll():
            while not stop.wait(0.3):
                report(Progress(current["stage"], min(done + _partial_bytes(blobs), total), total))

        poller = threading.Thread(target=_poll, daemon=True, name="AURON-KokoroProgress")
        poller.start()
        try:
            for f in todo:
                current["stage"] = ("Downloading AURON's voice" if f.endswith(".pth")
                                    else f"Downloading {Path(f).name}")
                last_err: Optional[Exception] = None
                for attempt in range(1, retries + 1):
                    try:
                        hf_hub_download(repo_id=REPO_ID, filename=f)
                        last_err = None
                        break
                    except Exception as e:  # network blip: the next try resumes
                        last_err = e
                        current["stage"] = f"Retrying {Path(f).name} ({attempt}/{retries})"
                        time.sleep(min(2 * attempt, 6))
                if last_err is not None:
                    stop.set()
                    report(Progress(f"Voice download failed: {str(last_err)[:160]}"))
                    return False
                done += sizes.get(f) or 0
        finally:
            stop.set()
            poller.join(timeout=1)
        report(Progress("Voice files downloaded", total, total))

    if not _install_spacy_model(report):
        return False

    removed = remove_female_voices()
    if removed:
        report(Progress(f"Removed the old female voice: {', '.join(removed)}"))

    ok = torch_ready(voices)
    report(Progress("AURON's offline voice is ready" if ok else "Voice is not complete yet"))
    return ok


def remove_female_voices() -> List[str]:
    """Delete female Kokoro voice files (af_heart and the like) from the cache.

    Older versions downloaded af_heart. Returns the names of the voices removed.
    Only files inside the Kokoro model's own cache folder are touched.
    """
    try:
        repo = _blobs_dir().parent
    except Exception:
        return []
    removed: List[str] = []
    for snap_voices in repo.glob("snapshots/*/voices"):
        for f in snap_voices.glob("*.pt"):
            if is_male_kokoro_voice(f.stem):
                continue
            try:
                target = f.resolve()
                f.unlink()
                # A symlinked snapshot points at a blob; remove that copy too.
                if target != f and repo in target.parents and target.is_file():
                    target.unlink()
            except OSError:
                continue
            if f.stem not in removed:
                removed.append(f.stem)
    return removed


def verify(voice: str = KOKORO_VOICE) -> Optional[str]:
    """Load Kokoro offline and render one word. Returns an error string, or None if OK."""
    if onnx_ready():
        try:
            from kokoro_onnx import Kokoro
            model, voices_file = onnx_paths()
            samples, _ = Kokoro(str(model), str(voices_file)).create(
                "hello", voice=voice, speed=1.0, lang="en-us")
            return None if len(samples) else "Kokoro produced no audio"
        except Exception as e:  # noqa: BLE001
            return f"{type(e).__name__}: {e}"
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        from kokoro import KPipeline
        lang = (voice[:1] or "a").lower()
        pipe = KPipeline(lang_code=lang)
        for _, _, audio in pipe("hello", voice=voice):
            if audio is not None:
                return None
        return "Kokoro produced no audio"
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    finally:
        os.environ.pop("HF_HUB_OFFLINE", None)


# ── Command line (used by Setup AURON.bat) ──────────────────────────────────

def _bar(p: Progress) -> str:
    if p.total_bytes <= 0:
        return p.stage
    width = 30
    filled = int(width * p.fraction)
    return f"[{'#' * filled}{'.' * (width - filled)}] {p.text()}"


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Download AURON's offline Kokoro voice.")
    ap.add_argument("--voice", action="append", default=[],
                    help="extra male Kokoro voice to fetch, e.g. bm_george (am_michael is always fetched)")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the test that loads Kokoro and renders one word")
    ap.add_argument("--check", action="store_true",
                    help="only report whether the voice is ready (exit 0 = ready)")
    args = ap.parse_args(argv)

    if args.check:
        ready = is_ready(args.voice)
        print("Kokoro voice ready." if ready else
              f"Kokoro voice not ready. Missing: {', '.join(str(p) for p in onnx_paths())}")
        return 0 if ready else 1

    lock = threading.Lock()
    last = {"line": ""}

    def show(p: Progress):
        line = _bar(p)
        with lock:
            if line == last["line"]:
                return
            pad = max(0, len(last["line"]) - len(line))
            if p.total_bytes > 0 and p.done_bytes < p.total_bytes:
                sys.stdout.write("\r" + line + " " * pad)
            else:
                sys.stdout.write("\r" + line + " " * pad + "\n")
            sys.stdout.flush()
            last["line"] = "" if not (p.total_bytes and p.done_bytes < p.total_bytes) else line

    print(f"Fetching AURON's offline voice (Kokoro, about {APPROX_TOTAL_MB} MB, one time only)…")
    if not download(show, args.voice):
        if not can_install():
            return 1
        print("\nThe voice did not finish downloading. AURON still works and will try again "
              "during first-run setup.")
        return 1
    if not args.no_verify:
        print("Testing the voice…")
        err = verify((args.voice or list(DEFAULT_VOICES))[0])
        if err:
            print(f"Kokoro is downloaded but could not start: {err}")
            return 2
        print("Voice test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
