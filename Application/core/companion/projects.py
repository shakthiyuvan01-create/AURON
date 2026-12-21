"""Notices which project the user is working on.

Two sources: what they say ("I'm working on the payments app", "my AURON
project") and the paths tools touch (run_command in C:\\code\\auron, a folder
analysed, a project checked). The result is a short human name such as
"auron", never a full path.
"""
from __future__ import annotations

import re
from pathlib import PureWindowsPath, PurePosixPath
from typing import Iterable, Optional

# Folder names that say nothing about the project itself.
_GENERIC = {
    "", "c:", "d:", "e:", "users", "user", "home", "desktop", "downloads", "documents",
    "onedrive", "projects", "project", "code", "dev", "src", "source", "repos", "repo",
    "github", "workspace", "work", "app", "apps", "application", "core", "lib", "libs",
    "tmp", "temp", "test", "tests", "build", "dist", "bin", "scripts", "program files",
    "appdata", "local", "roaming", "music", "pictures", "videos", "public", "mnt",
}

_SAY_PATTERNS = (
    re.compile(r"\b(?:working|work) on (?:the |my |our )?([A-Za-z0-9][\w\- .]{1,40}?)"
               r"(?: project| app| repo| site| website| bot| game)?(?=[.,!?]|$| today| right now| again| now)",
               re.IGNORECASE),
    re.compile(r"\b(?:my|our|the) ([A-Za-z0-9][\w\-]{1,30}) (?:project|app|repo|codebase|website|bot|game)\b",
               re.IGNORECASE),
    re.compile(r"\bproject (?:called |named )?[\"']?([A-Za-z0-9][\w\-]{1,30})", re.IGNORECASE),
)
# Things that look like a project name after "working on" but are not one.
_NOT_PROJECTS = {
    "it", "this", "that", "something", "stuff", "things", "a", "an", "the", "my", "code",
    "homework", "myself", "nothing", "everything", "a project", "a new project", "new project",
    "same", "same thing", "laptop", "computer", "pc", "bug", "fix", "the bug",
}

_PATH_ARGS = ("path", "folder", "folder_path", "cwd", "working_dir", "directory", "project",
              "project_path", "file", "file_path", "target")


def _clean(name: str) -> Optional[str]:
    name = re.sub(r"\s+", " ", name or "").strip(" .-_'\"").lower()
    if not name or name in _NOT_PROJECTS or name in _GENERIC or len(name) < 2:
        return None
    if len(name.split()) > 4:
        return None
    return name


def from_text(text: str, known: Iterable[str] = ()) -> Optional[str]:
    """The project named in what the user said, if any."""
    if not text:
        return None
    lowered = text.lower()
    # A project AURON already knows, mentioned by name, wins.
    for name in sorted(known, key=len, reverse=True):
        if len(name) >= 3 and re.search(rf"\b{re.escape(name)}\b", lowered):
            return name
    for pat in _SAY_PATTERNS:
        m = pat.search(text)
        if m:
            cleaned = _clean(m.group(1))
            if cleaned:
                return cleaned
    return None


def from_path(path: str) -> Optional[str]:
    """The project a path belongs to: the nearest meaningful folder name."""
    if not path or not isinstance(path, str) or len(path) > 400:
        return None
    p = PureWindowsPath(path) if ("\\" in path or re.match(r"^[A-Za-z]:", path)) else PurePosixPath(path)
    parts = list(p.parts)
    if parts and "." in parts[-1]:
        parts = parts[:-1]          # a file: look at its folders
    for part in reversed(parts):
        cleaned = _clean(part)
        if cleaned and not cleaned.startswith("."):
            return cleaned
    return None


def from_tool_args(args: dict) -> Optional[str]:
    """The project a tool call touched, read from its path-like arguments."""
    if not isinstance(args, dict):
        return None
    for key in _PATH_ARGS:
        value = args.get(key)
        if isinstance(value, str) and ("/" in value or "\\" in value):
            found = from_path(value)
            if found:
                return found
        elif isinstance(value, str) and key in ("project",):
            found = _clean(value)
            if found:
                return found
    command = args.get("command")
    if isinstance(command, str):
        m = re.search(r"\bcd\s+[\"']?([^\"'&|;]+)", command)
        if m:
            return from_path(m.group(1).strip())
    return None
