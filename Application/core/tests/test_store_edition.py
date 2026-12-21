"""Microsoft Store edition: user data in AppData, no self-editing, phone remote off by default."""
import json
import os
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(APP))


def test_data_goes_to_the_users_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("AURON_DATA_DIR", str(tmp_path))
    from core import app_paths
    assert app_paths.config_dir() == tmp_path / "config"
    assert app_paths.api_keys_file().parent.is_dir()
    assert app_paths.env_file() == tmp_path / ".env"
    persona = app_paths.persona_dir()
    assert (persona / "SOUL.md").is_file()          # seeded from the shipped copy
    assert APP not in tmp_path.parents


def test_windows_default_is_localappdata(monkeypatch, tmp_path):
    from core import app_paths
    monkeypatch.delenv("AURON_DATA_DIR", raising=False)
    monkeypatch.setattr(app_paths.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert app_paths._root() == tmp_path / "AURON"


def test_no_code_writes_next_to_the_app():
    """Writable folders must come from core.app_paths, not the install folder."""
    banned = ('/ "core" / "config"', '/ "core" / "memory"', '/ "core" / "data"',
              '/ "core" / "persona"', '/ "Data"', '/ ".env"')
    offenders = []
    for path in APP.rglob("*.py"):
        if "tests" in path.parts or path.name == "app_paths.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        offenders += [f"{path.relative_to(APP)}: {b}" for b in banned if b in text]
    assert offenders == []


def test_self_editing_features_are_gone():
    for rel in ("core/self_improve", "core/self_repair.py", "core/feature_ingest.py",
                "core/iris_protocol.py", "actions/dev_agent.py", "actions/ingested",
                "core/updater.py", "core/update_apply.py", "core/services/self_optimize.py"):
        assert not (APP / rel).exists(), rel
    for path in APP.rglob("*.py"):
        if "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        assert '"-m", "pip"' not in text, path


def test_phone_remote_is_off_until_switched_on(tmp_path, monkeypatch):
    monkeypatch.setenv("AURON_DATA_DIR", str(tmp_path))
    import importlib
    from core import settings_store
    importlib.reload(settings_store)
    assert settings_store.load_ui_prefs()["phone_remote"] is False
    settings_store.save_ui_prefs({"phone_remote": True})
    assert json.loads((tmp_path / "config" / "ui_settings.json").read_text())["phone_remote"] is True


def test_memory_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("AURON_DATA_DIR", str(tmp_path))
    from core.memory import memory_manager as mm
    mm.update_memory({"identity": {"name": "Kedasu"}})
    assert mm.load_memory()["identity"]["name"]["value"] == "Kedasu"
    assert "identity/name: Kedasu" in mm.format_memory_for_prompt(mm.load_memory())
    mm.append_chat("You", "hello")
    mm.append_chat("AURON", "hi there")
    assert "AURON: hi there" in mm.recent_chat_context()
    assert (tmp_path / "memory" / "chat_history.jsonl").is_file()


def test_confirm_runs_only_after_yes(monkeypatch):
    from core import confirm
    shown, logs, ran = [], [], []
    confirm.bind(lambda t, d: shown.append(t), lambda: None, logs.append)
    reply = confirm.request("k", "Do it", "detail", lambda: ran.append(1) or "ok")
    assert "Waiting" in reply and shown == ["Do it"] and ran == []
    assert confirm.pending_title() == "Do it"
    confirm.resolve(False)
    assert ran == [] and confirm.pending_title() == ""
    import threading
    done = threading.Event()
    confirm.request("k", "Do it", "detail", lambda: (ran.append(1), done.set()) and "ok")
    confirm.resolve(True)
    assert done.wait(2) and ran == [1]


def test_app_names_fold():
    from core import appidentity
    assert appidentity.fold("VS Code") == "vscode"
    assert appidentity._matches("vscode", "Code.exe", "main.py - Visual Studio Code")
    assert appidentity._matches("word", "WINWORD.EXE", "Doc1 - Word")
    assert not appidentity._matches("word", "notepad.exe", "Untitled - Notepad")
