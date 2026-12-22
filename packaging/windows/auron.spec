# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AURON (one-folder build).

Build from the repository root:

    pyinstaller --noconfirm --clean --distpath dist --workpath build packaging/windows/auron.spec

Output: dist/AURON/AURON.exe plus everything it needs. ``contents_directory='.'``
keeps the folder laid out like Application/ (core/, actions/, assets/ next to
AURON.exe), which is what AURON's ``Path(__file__).parent.parent`` lookups expect.

The Python source of AURON itself is also copied in as plain files, because
several loaders discover features by globbing ``actions/*.py``, ``plugins/*.py``
and so on. Third-party packages stay compiled inside the bundle.

Environment variables read here:
    AURON_VERSION   e.g. 1.0.42 (defaults to 1.0.0)
    AURON_COMMIT    git commit the build came from (optional)
"""
import os
import re
import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
sys.path.insert(0, str(SPEC_DIR.parent / "shared"))
import auron_bundle  # noqa: E402  (packaging/shared/auron_bundle.py)

ROOT = auron_bundle.ROOT
APP = auron_bundle.APP
BUILD_TMP = ROOT / "build" / "auron-generated"

VERSION = os.environ.get("AURON_VERSION", "1.0.0").strip() or "1.0.0"
COMMIT = os.environ.get("AURON_COMMIT", "").strip()

# What gets shipped (AURON's files, its modules, third-party data files) is
# listed once in packaging/shared/auron_bundle.py for both Windows and macOS.
datas, binaries, hiddenimports = auron_bundle.third_party()
hiddenimports += auron_bundle.app_modules()
hiddenimports += auron_bundle.EXTRA_HIDDEN
datas += auron_bundle.app_files()

# version.json next to AURON.exe (read by the launcher and the updater).
datas.append((str(auron_bundle.version_json(BUILD_TMP, VERSION, COMMIT)), "."))

# Windows file properties (right-click → Properties → Details).
version_file = None
if os.name == "nt":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo,
    )

    nums = [int(x) for x in re.findall(r"\d+", VERSION)[:4]]
    nums += [0] * (4 - len(nums))
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=tuple(nums), prodvers=tuple(nums)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "Yuvan"),
                StringStruct("LegalCopyright", "AURON (c) 2026 Yuvan. Third-party credits: NOTICE.md"),
                StringStruct("FileDescription", "AURON personal voice assistant"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "AURON"),
                StringStruct("OriginalFilename", "AURON.exe"),
                StringStruct("ProductName", "AURON"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

a = Analysis(
    [str(SPEC_DIR / "auron_launcher.py")],
    # core/ too: run as a script, main.py puts its own folder on sys.path and some
    # modules rely on that (e.g. "from config import is_windows" = core/config).
    pathex=[str(APP), str(APP / "core")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    runtime_hooks=[],
    excludes=auron_bundle.EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AURON",
    icon=str(APP / "assets" / "logo" / "auron.ico"),
    version=version_file,
    console=False,
    debug=False,
    strip=False,
    upx=False,  # UPX-packed exes trip antivirus and Smart App Control far more often
    contents_directory=".",  # keep core/, actions/, assets/ right next to AURON.exe
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AURON",
)
