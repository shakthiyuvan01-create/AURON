"""AURON.exe must not open console windows for the programs it starts."""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

LAUNCHER = Path(__file__).resolve().parents[3] / "packaging" / "windows" / "auron_launcher.py"
_spec = importlib.util.spec_from_file_location("auron_launcher_under_test", LAUNCHER)
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)

NO_WINDOW = 0x08000000
NEW_CONSOLE = 0x00000010
DETACHED = 0x00000008


class NoWindowFlagsTest(unittest.TestCase):
    def test_plain_call_gets_no_window(self):
        self.assertEqual(launcher._no_window_flags(0), NO_WINDOW)
        self.assertEqual(launcher._no_window_flags(None), NO_WINDOW)

    def test_other_flags_are_kept(self):
        new_group = 0x00000200
        self.assertEqual(launcher._no_window_flags(new_group), new_group | NO_WINDOW)

    def test_explicit_console_choices_are_respected(self):
        for flags in (NEW_CONSOLE, DETACHED, DETACHED | NO_WINDOW, NO_WINDOW):
            self.assertEqual(launcher._no_window_flags(flags), flags)

    def test_not_applied_off_windows(self):
        if sys.platform == "win32":
            self.skipTest("Windows only patches when there is no console")
        before = subprocess.Popen.__init__
        self.assertFalse(launcher._hide_child_consoles())
        self.assertIs(subprocess.Popen.__init__, before)

    def test_patch_injects_flag(self):
        seen = {}

        def fake_init(self, *args, **kwargs):
            seen.update(kwargs)

        class FakePopen:
            __init__ = fake_init

        fake_subprocess = mock.MagicMock(Popen=FakePopen)
        fake_ctypes = mock.MagicMock()
        fake_ctypes.windll.kernel32.GetConsoleWindow.return_value = 0
        with mock.patch.object(launcher.os, "name", "nt"), \
                mock.patch.dict(sys.modules, {"subprocess": fake_subprocess, "ctypes": fake_ctypes}):
            self.assertTrue(launcher._hide_child_consoles())
            FakePopen(["cmd.exe", "/c", "exit"])
            self.assertEqual(seen["creationflags"], NO_WINDOW)
            FakePopen(["pip"], creationflags=NEW_CONSOLE)
            self.assertEqual(seen["creationflags"], NEW_CONSOLE)

    def test_patch_skipped_with_console(self):
        fake_ctypes = mock.MagicMock()
        fake_ctypes.windll.kernel32.GetConsoleWindow.return_value = 1234
        with mock.patch.object(launcher.os, "name", "nt"), \
                mock.patch.dict(sys.modules, {"ctypes": fake_ctypes}):
            self.assertFalse(launcher._hide_child_consoles())


if __name__ == "__main__":
    unittest.main()
