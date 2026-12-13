"""Offline tests for reusing keys from an earlier IRA on a fresh install."""
import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import key_carryover as kc  # noqa: E402
from core import onboarding as ob  # noqa: E402

GEM = "AIzaSyTESTKEY0000000000000000000000000"


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    """A new install dir with no keys, plus a fake user home to search."""
    install = tmp_path / "Programs" / "IRA"
    (install / "core" / "config").mkdir(parents=True)
    monkeypatch.setattr(kc, "BASE_DIR", install)
    monkeypatch.setattr(kc, "CONFIG_DIR", install / "core" / "config")
    monkeypatch.setattr(kc, "API_FILE", install / "core" / "config" / "api_keys.json")
    monkeypatch.setattr(kc, "ENV_FILE", install / ".env")
    monkeypatch.setattr(kc, "MARKER", install / "core" / "config" / "key_carryover.json")
    for k in ("GEMINI_API_KEY", "XKIRO_API_KEY", "XKIRO_MODEL", "GROQ_API_KEY",
              "IRA_SKIP_KEY_IMPORT", "IRA_IMPORT_KEYS_FROM"):
        monkeypatch.delenv(k, raising=False)
    downloads = tmp_path / "home" / "Downloads"
    downloads.mkdir(parents=True)
    return install, downloads


def _old_ira(root: Path, gemini="", env="", nested="Application") -> Path:
    app = root / nested if nested else root
    (app / "core" / "config").mkdir(parents=True, exist_ok=True)
    if gemini:
        (app / "core" / "config" / "api_keys.json").write_text(
            json.dumps({"gemini_api_key": gemini, "os_system": "windows"}), encoding="utf-8")
    if env:
        (app / ".env").write_text(env, encoding="utf-8")
    return app


def test_copies_gemini_and_xkiro_from_downloads_ira(fresh):
    install, downloads = fresh
    _old_ira(downloads / "IRA", gemini=GEM,
             env="# keys\nXKIRO_API_KEY=\"xk-abc\"\nGROQ_API_KEY=\nXKIRO_MODEL=cohere/command-a\n")
    copied = kc.run_once([downloads])
    assert copied == ["Gemini", "XKIRO_API_KEY"]
    cfg = json.loads((install / "core" / "config" / "api_keys.json").read_text())
    assert cfg["gemini_api_key"] == GEM
    env = kc.parse_env(install / ".env")
    assert env == {"XKIRO_API_KEY": "xk-abc", "XKIRO_MODEL": "cohere/command-a"}
    assert os.environ["GEMINI_API_KEY"] == GEM
    # The marker records where they came from, never the key itself.
    marker = (install / "core" / "config" / "key_carryover.json").read_text()
    assert GEM not in marker and "xk-abc" not in marker


def test_gemini_only_in_env_as_google_api_key(fresh):
    install, downloads = fresh
    _old_ira(downloads / "Ira-V1.0-main" / "Ira-V1.0-main", env=f"GOOGLE_API_KEY={GEM}\n")
    assert kc.run_once([downloads]) == ["Gemini"]
    assert json.loads(kc.API_FILE.read_text())["gemini_api_key"] == GEM


def test_newest_copy_wins(fresh):
    install, downloads = fresh
    old = _old_ira(downloads / "IRA-old", gemini="AIzaOLD" + "0" * 30)
    new = _old_ira(downloads / "IRA", gemini=GEM)
    past = time.time() - 86400
    os.utime(old / "core" / "config" / "api_keys.json", (past, past))
    assert kc.find_existing_keys([downloads])[0] == new


def test_does_nothing_when_install_already_has_a_key(fresh):
    install, downloads = fresh
    kc.API_FILE.write_text(json.dumps({"gemini_api_key": "AIzaMINE" + "0" * 30}))
    _old_ira(downloads / "IRA", gemini=GEM, env="XKIRO_API_KEY=xk\n")
    assert kc.run_once([downloads]) == []
    assert json.loads(kc.API_FILE.read_text())["gemini_api_key"].startswith("AIzaMINE")


def test_runs_only_once_and_falls_back_to_prompt(fresh):
    install, downloads = fresh
    assert kc.run_once([downloads]) == []          # nothing to find: onboarding asks
    _old_ira(downloads / "IRA", gemini=GEM)
    assert kc.run_once([downloads]) == []          # marker: no second search
    assert not kc.API_FILE.exists()


def test_ignores_unrelated_folders_and_itself(fresh, monkeypatch):
    install, downloads = fresh
    _old_ira(downloads / "SomethingElse", gemini=GEM)
    assert kc.find_existing_keys([downloads]) == (None, {})
    kc.API_FILE.write_text(json.dumps({"gemini_api_key": GEM}))
    assert kc.find_existing_keys([install.parent]) == (None, {})


def test_explicit_folder_and_opt_out(fresh, monkeypatch, tmp_path):
    install, downloads = fresh
    elsewhere = _old_ira(tmp_path / "D" / "MyAssistant", gemini=GEM, nested="")
    monkeypatch.setenv("IRA_SKIP_KEY_IMPORT", "1")
    assert kc.run_once([downloads]) == []
    monkeypatch.delenv("IRA_SKIP_KEY_IMPORT")
    monkeypatch.setenv("IRA_IMPORT_KEYS_FROM", str(elsewhere))
    assert kc.run_once([downloads]) == ["Gemini"]


def test_onboarding_note(fresh, monkeypatch):
    install, downloads = fresh
    _old_ira(downloads / "IRA", gemini=GEM, env="XKIRO_API_KEY=xk\n")
    kc.run_once([downloads])
    note = ob.carried_over_note()
    assert "Gemini, Xkiro keys" in note and str(downloads / "IRA") in note
    assert GEM not in note
