# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for IRA (one-folder build).

Build from the repository root:

    pyinstaller --noconfirm --clean --distpath dist --workpath build packaging/windows/ira.spec

Output: dist/IRA/IRA.exe plus everything it needs. ``contents_directory='.'``
keeps the folder laid out like Application/ (core/, actions/, assets/ next to
IRA.exe), which is what IRA's ``Path(__file__).parent.parent`` lookups expect.

The Python source of IRA itself is also copied in as plain files, because
several loaders discover features by globbing ``actions/*.py``, ``plugins/*.py``
and so on. Third-party packages stay compiled inside the bundle.

Environment variables read here:
    IRA_VERSION   e.g. 1.0.42 (defaults to 1.0.0)
    IRA_COMMIT    git commit the build came from (optional)
"""
import os
import re
import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
sys.path.insert(0, str(SPEC_DIR.parent / "shared"))
import ira_bundle  # noqa: E402  (packaging/shared/ira_bundle.py)

ROOT = ira_bundle.ROOT
APP = ira_bundle.APP
BUILD_TMP = ROOT / "build" / "ira-generated"

VERSION = os.environ.get("IRA_VERSION", "1.0.0").strip() or "1.0.0"
COMMIT = os.environ.get("IRA_COMMIT", "").strip()

# What gets shipped (IRA's files, its modules, third-party data files) is
# listed once in packaging/shared/ira_bundle.py for both Windows and macOS.
datas, binaries, hiddenimports = ira_bundle.third_party()
hiddenimports += ira_bundle.app_modules()
hiddenimports += ira_bundle.EXTRA_HIDDEN
datas += ira_bundle.app_files()

# version.json next to IRA.exe (read by the launcher and the updater).
datas.append((str(ira_bundle.version_json(BUILD_TMP, VERSION, COMMIT)), "."))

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
                StringStruct("CompanyName", "IRA"),
                StringStruct("FileDescription", "IRA personal voice assistant"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "IRA"),
                StringStruct("OriginalFilename", "IRA.exe"),
                StringStruct("ProductName", "IRA"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

a = Analysis(
    [str(SPEC_DIR / "ira_launcher.py")],
    # core/ too: run as a script, main.py puts its own folder on sys.path and some
    # modules rely on that (e.g. "from config import is_windows" = core/config).
    pathex=[str(APP), str(APP / "core")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    runtime_hooks=[],
    excludes=ira_bundle.EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IRA",
    icon=str(APP / "assets" / "logo" / "ira.ico"),
    version=version_file,
    console=False,
    debug=False,
    strip=False,
    upx=False,  # UPX-packed exes trip antivirus and Smart App Control far more often
    contents_directory=".",  # keep core/, actions/, assets/ right next to IRA.exe
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="IRA",
)
