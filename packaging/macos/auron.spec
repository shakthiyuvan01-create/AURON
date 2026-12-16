# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AURON.app (macOS).

Build from the repository root, on a Mac:

    pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/macos/auron.spec

Output: dist/AURON.app. packaging/macos/build_dmg.sh wraps it in AURON.dmg.

Differences from the Windows spec:
  * AURON's own modules are left out of the frozen archive and shipped only as
    plain files (a payload, listed in auron_payload.json). The launcher copies
    them to ~/Library/Application Support/AURON/app and imports them from there,
    because AURON writes next to its own code and an app bundle must stay
    read-only. They are still analysed, so their dependencies get bundled.
  * The bundle gets an Info.plist with the privacy prompts macOS shows for the
    microphone, camera, and controlling other apps.

Environment variables read here:
    AURON_VERSION   e.g. 1.0.42 (defaults to 1.0.0)
    AURON_COMMIT    git commit the build came from (optional)
"""
import json
import os
import sys
from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
sys.path.insert(0, str(SPEC_DIR.parent / "shared"))
import auron_bundle  # noqa: E402  (packaging/shared/auron_bundle.py)

ROOT = auron_bundle.ROOT
APP = auron_bundle.APP
BUILD_TMP = ROOT / "build" / "auron-generated-macos"
BUILD_TMP.mkdir(parents=True, exist_ok=True)

VERSION = os.environ.get("AURON_VERSION", "1.0.0").strip() or "1.0.0"
COMMIT = os.environ.get("AURON_COMMIT", "").strip()

datas, binaries, hiddenimports = auron_bundle.third_party()
hiddenimports += auron_bundle.app_modules()
hiddenimports += auron_bundle.EXTRA_HIDDEN
hiddenimports += ["auron_launcher"]

payload = auron_bundle.app_files()
datas += payload
datas.append((str(auron_bundle.version_json(BUILD_TMP, VERSION, COMMIT)), "."))

# The list of payload files the launcher copies out of the bundle.
manifest = BUILD_TMP / "auron_payload.json"
manifest.write_text(json.dumps(sorted(
    str(Path(dest) / Path(src).name) if dest != "." else Path(src).name
    for src, dest in payload
), indent=0), encoding="utf-8")
datas.append((str(manifest), "."))

a = Analysis(
    [str(SPEC_DIR / "auron_mac_launcher.py")],
    # core/ too: run as a script, main.py puts its own folder on sys.path and some
    # modules rely on that (e.g. "from config import is_windows" = core/config).
    pathex=[str(APP), str(APP / "core"), str(SPEC_DIR.parent / "windows")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    runtime_hooks=[],
    excludes=auron_bundle.EXCLUDES,
    noarchive=False,
)

# Keep AURON's own modules out of the archive: they are imported from the
# writable copy instead (see the docstring). Third-party code stays frozen.
_app_root = str(APP.resolve()) + os.sep
a.pure = [entry for entry in a.pure
          if not (entry[1] and str(Path(entry[1]).resolve()).startswith(_app_root))]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AURON",
    console=False,
    debug=False,
    strip=False,
    upx=False,
    argv_emulation=False,
    target_arch=None,          # the build machine's own (arm64 on GitHub's macos-15)
    codesign_identity=None,    # signed afterwards by build_dmg.sh
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="AURON")

app = BUNDLE(
    coll,
    name="AURON.app",
    icon=str(APP / "assets" / "logo" / "auron-logo.png"),
    bundle_identifier="com.auron.assistant",
    version=VERSION,
    info_plist={
        "CFBundleName": "AURON",
        "CFBundleDisplayName": "AURON",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.productivity",
        "NSMicrophoneUsageDescription": "AURON listens for your voice commands.",
        "NSCameraUsageDescription": "AURON uses the camera for camera vision, hand gestures and face lock.",
        "NSAppleEventsUsageDescription": "AURON controls music, windows and settings when you ask it to.",
        "NSSpeechRecognitionUsageDescription": "AURON turns what you say into text.",
        "NSLocationWhenInUseUsageDescription": "AURON uses your location for local weather.",
    },
)
