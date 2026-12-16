"""
core/legacy_name.py — carry data over from the old product name.

AURON used to be called IRA, and kept its data in folders named "IRA"
(%LOCALAPPDATA%\\IRA, %APPDATA%\\IRA, ~/Library/Application Support/IRA, ...).
``adopt_legacy_dir`` moves such a folder to its new AURON name the first time
it is needed, so settings, memory, sign-ins and the face lock carry over.

Standard library only: core/updater.py and core/update_apply.py import it too.
"""
from __future__ import annotations

from pathlib import Path

LEGACY_NAME = "IRA"
NEW_NAME = "AURON"


def adopt_legacy_dir(new: Path) -> Path:
    """Return the folder to use in place of ``new`` (a path ending in "AURON").

    If ``new`` does not exist yet but the old "IRA" folder next to it does, the
    old folder is renamed to ``new``.  If the rename fails (for example because
    a file in it is open), the old folder is returned so nothing is lost.
    """
    new = Path(new)
    if new.name != NEW_NAME or new.exists():
        return new
    old = new.with_name(LEGACY_NAME)
    if not old.is_dir():
        return new
    try:
        old.rename(new)
        return new
    except OSError:
        return old
