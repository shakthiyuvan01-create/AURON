"""Offline tests for the self-updater: version detection, file swap, data protection, rollback."""
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import update_apply, updater  # noqa: E402


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dest = self.tmp / "AURON"
        self.src = self.tmp / "dl" / "files" / "AURON-abc"
        _write(self.dest, "Application/core/main.py", "old main")
        _write(self.dest, "Application/core/gone.py", "removed upstream")
        _write(self.dest, "Application/core/persona/USER.md", "my own notes")
        _write(self.dest, "Application/core/config/api_keys.json", '{"key": "secret"}')
        _write(self.dest, "Application/requirements.txt", "a\n")
        (self.dest / "Runtime").mkdir()
        (self.dest / "Runtime" / "auron_update_manifest.json").write_text(json.dumps([
            "Application/core/main.py", "Application/core/gone.py"]))

        _write(self.src, "Application/core/main.py", "new main")
        _write(self.src, "Application/core/new_feature.py", "brand new")
        _write(self.src, "Application/core/persona/USER.md", "template")
        _write(self.src, "Application/core/persona/SOUL.md", "starter soul")
        _write(self.src, "Application/requirements.txt", "a\n")
        _write(self.src, "Launch AURON.vbs", "launcher")

    def run_apply(self, *extra):
        return update_apply.main(["--pid", str(_dead_pid()), "--src", str(self.src),
                                  "--dest", str(self.dest), "--sha", "abc123",
                                  "--version", "1.0.9", *extra])

    def test_swaps_code_and_keeps_personal_data(self):
        self.assertEqual(self.run_apply(), 0)
        app = self.dest / "Application" / "core"
        self.assertEqual((app / "main.py").read_text(), "new main")
        self.assertEqual((app / "new_feature.py").read_text(), "brand new")
        self.assertFalse((app / "gone.py").exists())
        self.assertEqual((app / "persona" / "USER.md").read_text(), "my own notes")
        self.assertEqual((app / "persona" / "SOUL.md").read_text(), "starter soul")
        self.assertEqual((app / "config" / "api_keys.json").read_text(), '{"key": "secret"}')
        state = json.loads((self.dest / "Runtime" / "auron_version.json").read_text())
        self.assertEqual((state["sha"], state["version"]), ("abc123", "1.0.9"))
        res = json.loads((self.dest / "Runtime" / "updates" / "last_result.json").read_text())
        self.assertTrue(res["ok"])

    def test_rolls_back_when_a_copy_fails(self):
        real_copy = update_apply._copy

        def flaky(src, dst, tries=10):
            if Path(src).name == "new_feature.py":
                raise PermissionError("locked")
            real_copy(src, dst, tries)

        with mock.patch.object(update_apply, "_copy", side_effect=flaky):
            self.assertEqual(self.run_apply(), 1)
        app = self.dest / "Application" / "core"
        self.assertEqual((app / "main.py").read_text(), "old main")
        self.assertTrue((app / "gone.py").exists())
        self.assertFalse((self.dest / "Runtime" / "auron_version.json").exists())

    @unittest.skipUnless(sys.platform == "win32", "hidden files are a Windows attribute")
    def test_overwrites_hidden_files(self):
        _write(self.dest, "README.md", "old readme")
        _write(self.src, "README.md", "new readme")
        update_apply._set_file_attributes(self.dest / "README.md", 0x2)    # hidden
        self.assertEqual(self.run_apply(), 0)
        self.assertEqual((self.dest / "README.md").read_text(), "new readme")
        self.assertTrue(update_apply._file_attributes(self.dest / "README.md") & 0x2)

    def test_reinstalls_packages_only_when_requirements_change(self):
        with mock.patch.object(update_apply, "install_requirements") as pip:
            self.run_apply()
            pip.assert_not_called()
        _write(self.src, "Application/requirements.txt", "a\nb\n")
        with mock.patch.object(update_apply, "install_requirements") as pip:
            self.run_apply()
            pip.assert_called_once()


class VersionTests(unittest.TestCase):
    def test_reads_runtime_state_then_git_head(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = root / "Runtime" / "auron_version.json"
            git = root / ".git"
            (git / "refs" / "heads").mkdir(parents=True)
            (git / "HEAD").write_text("ref: refs/heads/main\n")
            (git / "refs" / "heads" / "main").write_text("f00d" * 10 + "\n")
            with mock.patch.multiple(updater, ROOT_DIR=root, STATE_FILE=state,
                                     APP_VERSION_FILE=root / "Application" / "version.json"):
                self.assertEqual(updater.installed_version()["sha"], "f00d" * 10)
                state.parent.mkdir()
                state.write_text(json.dumps({"sha": "abc", "version": "1.0.3"}))
                self.assertEqual(updater.installed_version(), {"sha": "abc", "version": "1.0.3"})
                self.assertEqual(updater.installed_label(), "v1.0.3")

    def test_no_update_when_already_on_latest(self):
        latest = updater.UpdateInfo(sha="abc", version="1.0.3", url="u")
        with mock.patch.object(updater, "latest_build", return_value=latest), \
             mock.patch.object(updater, "installed_version",
                               return_value={"sha": "abc", "version": "1.0.3"}):
            self.assertIsNone(updater.check_for_update())
        with mock.patch.object(updater, "latest_build", return_value=latest), \
             mock.patch.object(updater, "installed_version",
                               return_value={"sha": "old", "version": "1.0.2"}):
            self.assertIs(updater.check_for_update(), latest)

    def test_release_metadata_from_version_asset(self):
        rel = {"tag_name": "build-7", "body": "notes", "published_at": "t",
               "assets": [{"name": "version.json", "browser_download_url": "V"},
                          {"name": "AURON-Setup.exe", "browser_download_url": "S"},
                          {"name": "AURON.dmg", "browser_download_url": "D"}]}

        def fake(url):
            return rel if url.endswith("/releases/latest") else {"version": "1.0.7",
                                                                  "commit": "c0ffee"}
        with mock.patch.object(updater, "_get_json", side_effect=fake), \
             mock.patch.object(updater, "FROZEN", False):
            info = updater.latest_build()
        self.assertEqual((info.sha, info.version, info.label), ("c0ffee", "1.0.7", "v1.0.7"))
        self.assertTrue(info.url.endswith("/zip/c0ffee"))
        with mock.patch.object(updater, "_get_json", side_effect=fake), \
             mock.patch.object(updater, "FROZEN", True), \
             mock.patch.object(updater, "SETUP_ASSET", "AURON-Setup.exe"):
            self.assertEqual(updater.latest_build().url, "S")
        # The packaged Mac app installs AURON.dmg from the same release.
        with mock.patch.object(updater, "_get_json", side_effect=fake), \
             mock.patch.object(updater, "FROZEN", True), \
             mock.patch.object(updater, "SETUP_ASSET", "AURON.dmg"):
            self.assertEqual(updater.latest_build().url, "D")


class GitCheckoutTests(unittest.TestCase):
    def test_git_checkout_is_never_auto_updated(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / ".git").mkdir()
            events = []
            service = updater.UpdateService(lambda kind, info, extra: events.append(kind))
            with mock.patch.multiple(updater, ROOT_DIR=root, FROZEN=False), \
                 mock.patch.object(updater, "check_for_update") as check, \
                 mock.patch.object(updater, "launch_apply") as apply:
                service._check(manual=False)
                service.ready = updater.UpdateInfo(sha="new", version="1.0.9", url="u")
                service.apply_on_exit()
                self.assertEqual(updater._cli([]), 0)
            check.assert_not_called()
            apply.assert_not_called()
            self.assertEqual(events, [])


class DownloadTests(unittest.TestCase):
    def test_stages_zip_and_remembers_it(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            z = d / "src.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("AURON-c0ffee/Application/core/main.py", "x")
            info = updater.UpdateInfo(sha="c0ffee" * 2, version="1.0.7", url=z.as_uri())
            ups = d / "Runtime" / "updates"
            with mock.patch.multiple(updater, UPDATES_DIR=ups, FROZEN=False,
                                     installed_version=lambda: {"sha": "old", "version": ""}):
                root = updater.download(info)
                self.assertTrue((root / "Application" / "core" / "main.py").exists())
                meta = json.loads((root / "Application" / "version.json").read_text())
                self.assertEqual(meta["version"], "1.0.7")
                staged = updater.staged_update()
                self.assertEqual((staged.sha, staged.staged_dir), (info.sha, root))

    def test_rejects_bad_sha256_and_accepts_good_sha256(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            z = d / "src.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("AURON-abc123/Application/core/main.py", "x")
            good_hash = updater._file_sha256(z)
            ups = d / "Runtime" / "updates"

            bad_info = updater.UpdateInfo(
                sha="deadbeef" * 2, version="1.0.8", url=z.as_uri(), sha256="0" * 64
            )
            with mock.patch.multiple(updater, UPDATES_DIR=ups, FROZEN=False):
                with self.assertRaises(RuntimeError) as cm:
                    updater.download(bad_info)
            self.assertIn("SHA-256 mismatch", str(cm.exception))
            self.assertFalse((ups / bad_info.sha[:12]).exists())

            good_info = updater.UpdateInfo(
                sha="abc12345" * 2, version="1.0.8", url=z.as_uri(), sha256=good_hash
            )
            with mock.patch.multiple(updater, UPDATES_DIR=ups, FROZEN=False):
                root = updater.download(good_info)
            self.assertTrue((root / "Application" / "core" / "main.py").exists())


if __name__ == "__main__":
    unittest.main()


class AutoInstallTests(unittest.TestCase):
    def test_checks_every_30_minutes(self):
        self.assertEqual(updater.CHECK_EVERY_S, 30 * 60)

    def test_installs_after_countdown_when_idle(self):
        t = updater.AutoInstallTimer(delay=30, postpone_s=1800, idle_s=5)
        self.assertEqual(t.tick(0, busy=False), "wait")
        t.arm(0)
        self.assertEqual(t.remaining(10), 20)
        self.assertEqual(t.tick(29, busy=False), "wait")
        self.assertEqual(t.tick(30, busy=False), "busy")     # quiet clock starts
        self.assertEqual(t.tick(35, busy=False), "install")
        self.assertFalse(t.armed)

    def test_waits_while_auron_is_speaking(self):
        t = updater.AutoInstallTimer(delay=30, postpone_s=1800, idle_s=5)
        t.arm(0)
        self.assertEqual(t.tick(30, busy=True), "busy")
        self.assertEqual(t.tick(100, busy=True), "busy")
        self.assertEqual(t.tick(101, busy=False), "busy")
        self.assertEqual(t.tick(103, busy=True), "busy")     # spoke again: restart quiet clock
        self.assertEqual(t.tick(104, busy=False), "busy")
        self.assertEqual(t.tick(109, busy=False), "install")

    def test_not_now_postpones(self):
        t = updater.AutoInstallTimer(delay=30, postpone_s=1800, idle_s=0)
        t.arm(0)
        t.postpone(20)
        self.assertEqual(t.tick(40, busy=False), "wait")
        self.assertEqual(t.remaining(40), 1780)
        self.assertEqual(t.tick(1820, busy=False), "install")

    def test_stops_auto_restarting_after_failures(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(updater, "UPDATES_DIR", Path(d)):
            self.assertTrue(updater.auto_install_allowed("abc"))
            for _ in range(updater.MAX_AUTO_ATTEMPTS):
                updater.note_auto_attempt("abc")
            self.assertFalse(updater.auto_install_allowed("abc"))
            self.assertTrue(updater.auto_install_allowed("def"))
            (Path(d) / "last_result.json").write_text(json.dumps({"ok": False, "sha": "def"}))
            self.assertFalse(updater.auto_install_allowed("def"))
