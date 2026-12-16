"""
core/legacy_name.py — carry data over from the old product name.

AURON used to be called IRA, and kept its data in files and folders named
after it (%LOCALAPPDATA%\\IRA, D:/IRA_Memory, ira_content.db, ...).
``adopt_legacy_dir`` moves such a file or folder to its AURON name the first
time it is needed, so settings, memory, sign-ins and the face lock carry over.

Standard library only.
"""
from __future__ import annotations

import re
from pathlib import Path

_OLD = "IRA"          # the old name


def legacy_twin(new: Path) -> Path:
    """``new`` with AURON / auron in its last part swapped for the old name."""
    new = Path(new)
    name = re.sub("AURON", _OLD, new.name)
    name = re.sub("auron", _OLD.lower(), name)
    return new.with_name(name)


def adopt_legacy_dir(new: Path) -> Path:
    """Return the path to use for ``new`` (a file or folder named with AURON).

    If ``new`` does not exist yet but its old-name twin does, the twin is
    renamed to ``new``.  If the rename fails (for example because a file in it
    is open), the old path is returned so nothing is lost.
    """
    new = Path(new)
    old = legacy_twin(new)
    if old == new or new.exists() or not old.exists():
        return new
    try:
        old.rename(new)
        return new
    except OSError:
        return old
