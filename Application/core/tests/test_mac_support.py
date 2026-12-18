"""core/mac_support: safe everywhere, and the Mac-only pieces build the right commands."""
import os
import sys
from datetime import datetime

import pytest

from core import mac_support


def test_everything_is_a_no_op_off_macos(monkeypatch):
    monkeypatch.setattr(mac_support, "IS_MAC", False)
    assert mac_support.osascript("beep") is None
    assert mac_support.media_key("play_pause") is False
    assert mac_support.set_wallpaper("/tmp/x.png") is False
    assert mac_support.frontmost_window() == ("", "")
    assert mac_support.key_state_reader() is None
    assert mac_support.autostart_enabled() is False
    assert mac_support.say_command("hi") is None
    assert mac_support.schedule_reminder(datetime(2030, 1, 1, 9, 0), "x")[0] is False


def test_install_shims_leaves_windows_alone(monkeypatch):
    monkeypatch.setattr(mac_support, "IS_MAC", False)
    had = hasattr(os, "startfile")
    mac_support.install_shims()
    assert hasattr(os, "startfile") == had


def test_applescript_strings_are_escaped():
    assert mac_support._as_string('say "hi" \\ bye') == '"say \\"hi\\" \\\\ bye"'


def test_say_speed_is_clamped(monkeypatch):
    monkeypatch.setattr(mac_support, "IS_MAC", True)
    assert mac_support.say_command("hi", 1.0) == ["say", "-r", "185", "hi"]
    assert mac_support.say_command("hi", 10)[2] == "500"
    assert mac_support.say_command("hi", 0.1)[2] == "90"


def test_media_volume_uses_system_volume(monkeypatch):
    calls = []
    monkeypatch.setattr(mac_support, "IS_MAC", True)
    monkeypatch.setattr(mac_support, "osascript", lambda s, timeout=8.0: calls.append(s) or "")
    assert mac_support.media_key("volume_up", 3)
    assert "set volume output volume (v + (6))" in calls[-1]
    assert mac_support.media_key("volume_down", 1)
    assert "(v + (-2))" in calls[-1]


def test_autostart_writes_and_removes_launch_agent(monkeypatch, tmp_path):
    monkeypatch.setattr(mac_support, "IS_MAC", True)
    monkeypatch.setattr(mac_support.Path, "home", classmethod(lambda cls: tmp_path))
    assert mac_support.set_autostart(True) is True
    plist = tmp_path / "Library" / "LaunchAgents" / "com.auron.assistant.plist"
    assert plist.exists()
    assert mac_support.set_autostart(False) is False
    assert not plist.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="needs CoreGraphics")
def test_key_state_reader_on_macos():
    reader = mac_support.key_state_reader()
    assert reader is not None
    assert reader(0x1B) in (True, False)
