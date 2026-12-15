"""Entry point for the packaged AURON.app (macOS).

It reuses the Windows launcher (packaging/windows/auron_launcher.py: the
``python``-style helper command lines, --selftest, --version, --setup-voice)
and adds the one thing a Mac app bundle needs on top:

AURON keeps its settings, memory and logs next to its own code, and some
features (self-improve, plugins) even edit that code. An app bundle must not
be written to: it may be read-only (a disk image, App Translocation of a
quarantined app) and changing it breaks the code signature. So AURON's own
files ship inside the bundle as a payload and are copied, once per version,
to a writable folder:

    ~/Library/Application Support/AURON/app/

AURON's modules are imported from there (the spec leaves them out of the frozen
archive), and AURON_APP_DIR points every "where am I installed" lookup at it.
Files the user owns there (api keys, settings, memory) are never overwritten:
only files that are part of the payload are copied.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "AURON"
# AURON used to be called IRA: move the old data folder (keys, memory) over.
if not SUPPORT_DIR.exists() and SUPPORT_DIR.with_name("IRA").is_dir():
    try:
        SUPPORT_DIR.with_name("IRA").rename(SUPPORT_DIR)
    except OSError:
        SUPPORT_DIR = SUPPORT_DIR.with_name("IRA")
APP_HOME = SUPPORT_DIR / "app"
STAMP = APP_HOME / ".payload-version"
MANIFEST = "auron_payload.json"


def _bundle_dir() -> Path:
    """Where PyInstaller unpacked the bundle (Contents/Frameworks), or the repo when run from source."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    return Path(__file__).resolve().parents[2] / "Application"


def _payload_stamp(bundle: Path) -> str:
    try:
        return (bundle / "version.json").read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"


def sync_payload() -> Path:
    """Copy AURON's files from the bundle to APP_HOME when the version changed."""
    bundle = _bundle_dir()
    if not getattr(sys, "frozen", False):
        return bundle                       # source checkout: run in place
    stamp = _payload_stamp(bundle)
    try:
        if STAMP.read_text(encoding="utf-8").strip() == stamp:
            return APP_HOME
    except OSError:
        pass

    APP_HOME.mkdir(parents=True, exist_ok=True)
    lock_path = SUPPORT_DIR / ".payload.lock"
    import fcntl
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)    # a helper process may start at the same time
        try:
            if STAMP.read_text(encoding="utf-8").strip() == stamp:
                return APP_HOME
        except OSError:
            pass
        files = json.loads((bundle / MANIFEST).read_text(encoding="utf-8"))
        for rel in files:
            src = bundle / rel
            dst = APP_HOME / rel
            if not src.is_file():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)          # follows the Frameworks -> Resources symlinks
        shutil.copy2(bundle / "version.json", APP_HOME / "version.json")
        # Stale bytecode from the previous version would shadow the new sources.
        for cache in APP_HOME.rglob("__pycache__"):
            shutil.rmtree(cache, ignore_errors=True)
        STAMP.write_text(stamp, encoding="utf-8")
    return APP_HOME


def _ensure_path() -> None:
    """Finder starts apps with a bare PATH; add Homebrew so ollama, git, code... are found."""
    extra = ["/opt/homebrew/bin", "/usr/local/bin"]
    parts = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin").split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(parts + [p for p in extra if p not in parts])


def main() -> None:
    _ensure_path()
    app_home = sync_payload()
    os.environ["AURON_APP_DIR"] = str(app_home)

    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here.parent / "windows"))   # source run; frozen has it bundled
    import auron_launcher

    auron_launcher._app_dir = lambda: str(app_home)     # noqa: SLF001 - one shared launcher
    auron_launcher.main()


if __name__ == "__main__":
    main()
