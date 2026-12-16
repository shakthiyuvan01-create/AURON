"""AURON used to be called IRA: old folders carry over and both names still wake it."""
from pathlib import Path

from core.legacy_name import adopt_legacy_dir
from core import fast_intents


def test_old_ira_folder_is_renamed(tmp_path: Path):
    (tmp_path / "IRA").mkdir()
    (tmp_path / "IRA" / "memory.json").write_text("{}")
    d = adopt_legacy_dir(tmp_path / "AURON")
    assert d == tmp_path / "AURON"
    assert (d / "memory.json").exists()
    assert not (tmp_path / "IRA").exists()


def test_existing_auron_folder_is_kept(tmp_path: Path):
    (tmp_path / "IRA").mkdir()
    (tmp_path / "AURON").mkdir()
    assert adopt_legacy_dir(tmp_path / "AURON") == tmp_path / "AURON"
    assert (tmp_path / "IRA").exists()


def test_no_old_folder(tmp_path: Path):
    assert adopt_legacy_dir(tmp_path / "AURON") == tmp_path / "AURON"


def test_protocol_heard_with_either_name():
    for said in ("auron protocol", "aaron protocol", "ira protocol", "iris protocol"):
        assert fast_intents._PROTOCOL.search(said), said
