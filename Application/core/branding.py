"""
core/branding.py — AURON's logo, in one place.

The artwork lives in assets/logo/:
  auron-logo.png   512x512 logo (window/taskbar icon, README, install site)
  auron.ico        multi-size Windows icon (taskbar, desktop shortcut, setup.exe)
  AURON.icns       macOS icon (AURON.app and the .dmg)

The logo is only used as an icon (shortcut, taskbar, window icon, installer, site).
It is not drawn inside AURON's own window UI.
"""
from __future__ import annotations

import sys
from pathlib import Path

LOGO_DIR = Path(__file__).resolve().parent.parent / "assets" / "logo"
LOGO_PNG = LOGO_DIR / "auron-logo.png"
LOGO_ICO = LOGO_DIR / "auron.ico"
APP_ID = "Yuvan.AURON.Assistant.1"


def set_windows_app_id() -> None:
    """Give AURON its own taskbar identity, so Windows shows AURON's icon instead of
    Python's. Must run before the first window is created."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def app_icon():
    """QIcon for windows and the taskbar (empty icon if the files are missing)."""
    from PyQt6.QtGui import QIcon
    icon = QIcon()
    for path in (LOGO_ICO, LOGO_PNG):
        if path.exists():
            icon.addFile(str(path))
    return icon


def logo_pixmap(size: int):
    """The logo scaled to size x size, or None if it is missing."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QPixmap
    if not LOGO_PNG.exists():
        return None
    pm = QPixmap(str(LOGO_PNG))
    if pm.isNull():
        return None
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
