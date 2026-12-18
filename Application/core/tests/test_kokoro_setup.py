"""Offline tests for the install-time Kokoro voice download (no network, no torch)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

huggingface_hub = pytest.importorskip("huggingface_hub")

from core import kokoro_setup as ks  # noqa: E402


@pytest.fixture()
def fake_hub(tmp_path, monkeypatch):
    """A fake Hugging Face cache: hf_hub_download writes a partial blob, then 'caches' the file."""
    blobs = tmp_path / "blobs"
    blobs.mkdir()
    cached: set = set()
    calls: list = []
    sizes = {"config.json": 2_000, "kokoro-v1_0.pth": 300_000, "voices/am_michael.pt": 50_000}

    def fake_download(repo_id, filename, **_):
        assert repo_id == ks.REPO_ID
        calls.append(filename)
        (blobs / "x.incomplete").write_bytes(b"0" * (sizes[filename] // 2))
        (blobs / "x.incomplete").unlink()
        cached.add(filename)
        return str(tmp_path / filename)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake_download)
    monkeypatch.setattr(ks, "_cached", lambda f: f in cached)
    monkeypatch.setattr(ks, "_file_size", lambda f: sizes.get(f, 0))
    monkeypatch.setattr(ks, "_blobs_dir", lambda: blobs)
    monkeypatch.setattr(ks, "kokoro_installed", lambda: True)
    monkeypatch.setattr(ks, "torch_kokoro_installed", lambda: True)
    monkeypatch.setattr(ks, "spacy_ready", lambda: True)
    # These tests cover the older PyTorch path: no ONNX voice on this PC.
    monkeypatch.setattr(ks, "onnx_installed", lambda: False)
    monkeypatch.setattr(ks, "can_install", lambda: False)
    monkeypatch.setattr(ks, "ONNX_DIR", tmp_path / "no-onnx")
    return {"cached": cached, "calls": calls, "sizes": sizes}


def test_needed_files_always_include_default_voice_and_reject_bad_names():
    files = ks.needed_files(["bm_george", "../evil", "AM_MICHAEL", "af_heart", "bf_emma"])
    assert files == ["config.json", "kokoro-v1_0.pth", "voices/am_michael.pt", "voices/bm_george.pt"]


def test_download_fetches_missing_files_and_reports_progress(fake_hub):
    seen = []
    assert ks.download(seen.append) is True
    assert fake_hub["calls"] == ["config.json", "kokoro-v1_0.pth", "voices/am_michael.pt"]
    total = sum(fake_hub["sizes"].values())
    sized = [p for p in seen if p.total_bytes]
    assert sized and all(p.total_bytes == total for p in sized)
    assert any(p.fraction == 1.0 for p in sized)
    assert ks.is_ready()


def test_download_skips_files_already_cached(fake_hub):
    fake_hub["cached"].update(ks.needed_files())
    assert ks.download() is True
    assert fake_hub["calls"] == []


def test_download_retries_then_fails_cleanly(fake_hub, monkeypatch):
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    attempts = []

    def flaky(repo_id, filename, **_):
        attempts.append(filename)
        raise OSError("connection reset")

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", flaky)
    seen = []
    assert ks.download(seen.append, retries=2) is False
    assert attempts == ["config.json", "config.json"]
    assert "failed" in seen[-1].stage


def test_download_without_kokoro_package_says_why(monkeypatch):
    monkeypatch.setattr(ks, "kokoro_installed", lambda: False)
    monkeypatch.setattr(ks, "onnx_installed", lambda: False)
    monkeypatch.setattr(ks, "torch_kokoro_installed", lambda: False)
    monkeypatch.setattr(ks, "can_install", lambda: False)
    seen = []
    assert ks.download(seen.append) is False
    assert "Python 3.10 to 3.13" in seen[-1].stage


def test_cli_check_reports_missing(fake_hub, capsys):
    assert ks.main(["--check"]) == 1
    assert "kokoro-v1.0.onnx" in capsys.readouterr().out
    fake_hub["cached"].update(ks.needed_files())
    assert ks.main(["--check"]) == 0


def test_cli_downloads_with_progress_bar(fake_hub, capsys):
    assert ks.main(["--no-verify"]) == 0
    out = capsys.readouterr().out
    assert "ready" in out


def test_cached_reads_a_real_hugging_face_cache_layout(tmp_path, monkeypatch):
    from huggingface_hub import constants
    repo = tmp_path / ("models--" + ks.REPO_ID.replace("/", "--"))
    (repo / "refs").mkdir(parents=True)
    (repo / "refs" / "main").write_text("abc123")
    snap = repo / "snapshots" / "abc123"
    (snap / "voices").mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "voices" / "am_michael.pt").write_bytes(b"x")
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    assert ks._cached("config.json")
    assert ks._cached("voices/am_michael.pt")
    assert ks.missing_files() == ["kokoro-v1_0.pth"]
    assert ks._blobs_dir() == repo / "blobs"


def test_remove_female_voices_keeps_male_voices(tmp_path, monkeypatch):
    from huggingface_hub import constants
    repo = tmp_path / ("models--" + ks.REPO_ID.replace("/", "--"))
    voices = repo / "snapshots" / "abc123" / "voices"
    voices.mkdir(parents=True)
    for name in ("af_heart", "bf_emma", "am_michael", "bm_george"):
        (voices / f"{name}.pt").write_bytes(b"x")
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    assert sorted(ks.remove_female_voices()) == ["af_heart", "bf_emma"]
    assert sorted(p.stem for p in voices.glob("*.pt")) == ["am_michael", "bm_george"]
    assert ks.remove_female_voices() == []


# ── ONNX voice (the default on new installs) ─────────────────────────────

class _FakeResponse:
    def __init__(self, data: bytes, status: int = 200):
        self.data, self.status_code = data, status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(f"HTTP {self.status_code}")

    def iter_content(self, n):
        for i in range(0, len(self.data), n):
            yield self.data[i:i + n]


@pytest.fixture()
def fake_onnx(tmp_path, monkeypatch):
    import requests
    sizes = {ks.ONNX_MODEL: 3000, ks.ONNX_VOICES: 500}
    calls = []

    def fake_get(url, headers=None, **_):
        name = url.rsplit("/", 1)[-1]
        calls.append((name, dict(headers or {})))
        start = int((headers or {}).get("Range", "bytes=0-")[6:-1] or 0)
        status = 206 if start else 200
        return _FakeResponse(b"x" * (sizes[name] - start), status)

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(ks, "ONNX_SIZES", sizes)
    monkeypatch.setattr(ks, "ONNX_DIR", tmp_path / "kokoro-onnx")
    monkeypatch.setattr(ks, "onnx_installed", lambda: True)
    monkeypatch.setattr(ks.time, "sleep", lambda s: None)
    monkeypatch.delenv("KOKORO_ONNX_MODEL", raising=False)
    monkeypatch.delenv("KOKORO_ONNX_VOICES", raising=False)
    return {"calls": calls, "sizes": sizes, "dir": tmp_path / "kokoro-onnx"}


def test_onnx_download_fetches_both_files_with_progress(fake_onnx):
    seen = []
    assert ks.download(seen.append) is True
    assert [c[0] for c in fake_onnx["calls"]] == [ks.ONNX_VOICES, ks.ONNX_MODEL]
    assert ks.is_ready()
    assert any(p.fraction == 1.0 for p in seen if p.total_bytes)
    assert seen[-1].stage == "AURON's offline voice is ready"


def test_onnx_download_resumes_a_partial_file(fake_onnx):
    fake_onnx["dir"].mkdir(parents=True)
    (fake_onnx["dir"] / (ks.ONNX_MODEL + ".part")).write_bytes(b"x" * 1000)
    assert ks.download_onnx() is True
    model_call = [h for n, h in fake_onnx["calls"] if n == ks.ONNX_MODEL][0]
    assert model_call == {"Range": "bytes=1000-"}
    assert (fake_onnx["dir"] / ks.ONNX_MODEL).stat().st_size == 3000


def test_onnx_truncated_file_is_not_ready(fake_onnx):
    fake_onnx["dir"].mkdir(parents=True)
    (fake_onnx["dir"] / ks.ONNX_MODEL).write_bytes(b"x" * 10)
    (fake_onnx["dir"] / ks.ONNX_VOICES).write_bytes(b"x" * 500)
    assert not ks.onnx_ready()


def test_missing_engine_is_installed_by_retry(fake_onnx, monkeypatch):
    """An install without kokoro-onnx gets it from pip, so RETRY really fixes it."""
    state = {"installed": False}
    monkeypatch.setattr(ks, "onnx_installed", lambda: state["installed"])
    monkeypatch.setattr(ks, "can_install", lambda: True)

    def fake_run(cmd, **_):
        assert cmd[1:4] == ["-m", "pip", "install"] and ks.ONNX_PACKAGE in cmd
        state["installed"] = True
        import types
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ks.subprocess, "run", fake_run)
    assert ks.download() is True
    assert ks.is_ready()


def test_env_paths_win_when_they_point_at_files(tmp_path, monkeypatch):
    model, voices = tmp_path / "m.onnx", tmp_path / "v.bin"
    model.write_bytes(b"1")
    voices.write_bytes(b"2")
    monkeypatch.setenv("KOKORO_ONNX_MODEL", str(model))
    monkeypatch.setenv("KOKORO_ONNX_VOICES", str(voices))
    assert ks.onnx_paths() == (model, voices)
    assert ks.onnx_files_ready()
