"""
core/update_history.py: the "Update history" list in Settings › Updates.

Two sources are combined:

* **GitHub commits** on ``main``: each commit message says what an update
  changed. AURON reads the newest ones and marks each as installed on this PC,
  not installed yet, or failed.
* **This PC's update log** (``Runtime/updates/history.json``): every check,
  download and install the updater did here, with its time and whether it
  worked. ``core/updater.py`` and ``core/update_apply.py`` append to it.

Only the standard library is used.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from core import updater

HISTORY_FILE = updater.UPDATES_DIR / "history.json"
MAX_ENTRIES = 200

# Status of one commit compared with what this PC runs.
CURRENT, INCLUDED, NEW, FAILED, UNKNOWN = "current", "included", "new", "failed", "unknown"
STATUS_LABEL = {
    CURRENT:  "Installed (running now)",
    INCLUDED: "Installed",
    NEW:      "Not installed yet",
    FAILED:   "Install failed",
    UNKNOWN:  "Unknown",
}


# ── This PC's log ───────────────────────────────────────────────────────────

def _read(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
    except Exception:
        return []


def record(event: str, ok: bool, *, version: str = "", sha: str = "",
           detail: str = "", path: Path | None = None) -> None:
    """Append one line to the log. ``event`` is check, download or install.

    Repeated identical results (the updater checks every 30 minutes) update the
    time of the last line instead of adding a new one.
    """
    path = path or HISTORY_FILE
    entries = _read(path)
    now = time.time()
    entry = {"time": now, "event": event, "ok": bool(ok), "version": version,
             "sha": sha, "detail": detail[:500]}
    last = entries[-1] if entries else None
    if last and all(last.get(k) == entry[k] for k in ("event", "ok", "sha", "detail")):
        last["time"] = now
        last["count"] = int(last.get("count", 1)) + 1
    else:
        entries.append(entry)
    entries = entries[-MAX_ENTRIES:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        print(f"[Updater] could not write update history: {e}")


def load_local(path: Path | None = None) -> list[dict]:
    """The log, newest first. Includes an install result the log missed."""
    path = path or HISTORY_FILE
    entries = _read(path)
    res = updater.last_result()
    if res.get("time") and not any(e.get("event") == "install"
                                   and abs(float(e.get("time", 0)) - float(res["time"])) < 300
                                   for e in entries):
        entries.append({"time": res["time"], "event": "install", "ok": bool(res.get("ok")),
                        "version": str(res.get("version", "")), "sha": res.get("sha", ""),
                        "detail": res.get("error", "")})
    return sorted(entries, key=lambda e: float(e.get("time", 0)), reverse=True)


# ── GitHub commits ──────────────────────────────────────────────────────────

def _split_message(msg: str) -> tuple[str, str]:
    """(title, details) of a commit message; a PR merge uses the PR's title."""
    lines = [ln.rstrip() for ln in (msg or "").strip().splitlines()]
    title = lines[0] if lines else ""
    rest = [ln for ln in lines[1:] if ln.strip()]
    if title.startswith("Merge pull request") and rest:
        title, rest = rest[0], rest[1:]
    rest = [ln for ln in rest if not ln.startswith(("Co-Authored-By:", "Claude-Session:",
                                                    "Signed-off-by:"))]
    return title.strip(), "\n".join(rest).strip()


def _is_noise(msg: str) -> bool:
    """Merges of one branch into another say nothing about what changed."""
    first = (msg or "").strip().splitlines()[0] if (msg or "").strip() else ""
    return first.startswith(("Merge branch", "Merge remote-tracking branch"))


def fetch_commits(limit: int = 30) -> list[dict]:
    """Newest commits on main: [{sha, title, details, date, author, url}]."""
    raw = updater._get_json(f"{updater.API}/commits?sha={updater.BRANCH}&per_page={limit}")
    out = []
    for c in raw if isinstance(raw, list) else []:
        info = c.get("commit") or {}
        msg = info.get("message") or ""
        title, details = _split_message(msg)
        out.append({
            "sha": c.get("sha", ""),
            "title": title or "(no message)",
            "details": details,
            "date": (info.get("committer") or {}).get("date")
                    or (info.get("author") or {}).get("date") or "",
            "author": (info.get("author") or {}).get("name", ""),
            "url": c.get("html_url", ""),
            "noise": _is_noise(msg),
        })
    return out


def classify(commits: list[dict], installed_sha: str, local: list[dict]) -> list[dict]:
    """Add ``status`` and ``installed_at`` to each commit (newest first).

    Commits newer than the installed one are not installed yet; it and the
    ones before it are part of this PC's build.
    """
    failed = {e.get("sha") for e in local if e.get("event") == "install" and not e.get("ok")}
    installed_at = {}
    for e in local:
        if e.get("event") == "install" and e.get("ok") and e.get("sha"):
            installed_at.setdefault(e["sha"], e.get("time"))
    idx = next((i for i, c in enumerate(commits)
                if installed_sha and c["sha"] == installed_sha), None)
    rows = []
    for i, c in enumerate(commits):
        row = dict(c)
        if idx is None:
            row["status"] = UNKNOWN if not installed_sha else NEW
        elif i < idx:
            row["status"] = NEW
        elif i == idx:
            row["status"] = CURRENT
        else:
            row["status"] = INCLUDED
        if row["status"] == NEW and c["sha"] in failed:
            row["status"] = FAILED
        row["installed_at"] = installed_at.get(c["sha"])
        rows.append(row)
    # A merged pull request and its own commit carry the same title: keep one.
    out, seen = [], set()
    for r in rows:
        if r.get("noise") and r["status"] != CURRENT:
            continue
        key = (r["title"], r["status"] in (CURRENT, INCLUDED))
        if key in seen and r["status"] != CURRENT:
            continue
        seen.add(key)
        out.append(r)
    return out


def load(limit: int = 30) -> dict:
    """Everything the Settings page shows. Safe to call from a worker thread."""
    local = load_local()
    v = updater.installed_version()
    out = {"installed": updater.installed_label(), "installed_sha": v["sha"],
           "git_checkout": updater.is_git_checkout(), "local": local,
           "commits": [], "error": ""}
    try:
        out["commits"] = classify(fetch_commits(limit), v["sha"], local)
    except Exception as e:                       # offline or rate-limited
        out["error"] = str(e)
    out["last_check"] = next((e for e in local if e.get("event") == "check"), None)
    out["last_install"] = next((e for e in local if e.get("event") == "install"), None)
    return out


# ── Formatting ──────────────────────────────────────────────────────────────

def fmt_time(value) -> str:
    """Local "19 Dec 2026, 7:51 PM" from epoch seconds or a GitHub ISO time."""
    if value in (None, ""):
        return ""
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(float(value))
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt = dt.astimezone()
        return dt.strftime("%d %b %Y, %I:%M %p").replace(" 0", " ").lstrip("0")
    except Exception:
        return str(value)


EVENT_LABEL = {"check": "Checked for updates", "download": "Downloaded update",
               "install": "Installed update"}


def describe(entry: dict) -> str:
    """One line for a log entry, e.g. "Installed update v1.0.9: failed (disk full)"."""
    what = EVENT_LABEL.get(entry.get("event", ""), entry.get("event", "Update"))
    ver = entry.get("version") or (entry.get("sha") or "")[:7]
    if ver and entry.get("event") != "check":
        what += f" {ver if '.' not in ver else 'v' + ver}"
    if entry.get("ok"):
        text = f"{what}: {entry['detail']}" if entry.get("detail") else f"{what}: done"
    else:
        text = f"{what}: failed" + (f" ({entry['detail']})" if entry.get("detail") else "")
    if int(entry.get("count", 1)) > 1:
        text += f" ({entry['count']} times)"
    return text
