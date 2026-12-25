"""
core/updater.py: keeps an installed AURON up to date with GitHub.

How it works
------------
1. Every merge to ``main`` publishes a GitHub Release
   (``.github/workflows/build-windows.yml``) whose ``version.json`` asset names
   the version and commit.  If no release exists yet, the latest commit on
   ``main`` is used instead (GitHub serves a zip of any commit).
2. On launch, and every 30 minutes, AURON asks GitHub for the latest build and
   compares it with the installed one (``Application/version.json``, then
   ``Runtime/auron_version.json``, then ``git HEAD``).
3. A newer build is downloaded in the background and unpacked into
   ``Runtime/updates/``.  Nothing in the running install is touched.
4. Once the download is ready AURON installs it by itself: a toast counts down
   (``AUTO_INSTALL_DELAY_S``), waits until AURON is not speaking or thinking,
   then restarts into the new build.  "Not now" puts it off for a while, and
   it also installs when AURON closes.  The install step is a small helper,
   ``core/update_apply.py``, is copied out of the install and started.  It waits
   for AURON to exit, swaps the files in place, installs new Python packages if
   ``requirements.txt`` changed, and starts AURON again.
   The packaged AURON.exe instead runs the new ``AURON-Setup.exe`` silently.

Only the standard library is used, so this module also runs on its own:

    Runtime\\.venv\\Scripts\\python.exe Application\\core\\updater.py --now

which is what ``Update AURON.bat`` does.  Turn automatic updates off by putting
``"auto_update": false`` in ``Application/core/config/ui_settings.json``.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REPO   = "shakthiyuvan01-create/AURON"
BRANCH = "main"
API    = f"https://api.github.com/repos/{REPO}"

# Packaged build (AURON.exe from the Setup installer) vs. a source install
# (Application/ + Runtime/.venv).  The packaged app updates by running the new
# AURON-Setup.exe; a source install swaps its files in place.
FROZEN      = bool(getattr(sys, "frozen", False))
IS_MAC      = sys.platform == "darwin"
# The packaged Mac app updates from AURON.dmg (built by build-macos.yml and
# attached to the same release); Windows runs AURON-Setup.exe.
SETUP_ASSET = "AURON.dmg" if IS_MAC else "AURON-Setup.exe"

APP_DIR     = Path(__file__).resolve().parent.parent       # .../AURON/Application
ROOT_DIR    = APP_DIR.parent                               # .../AURON
if FROZEN:
    # The Mac app runs AURON's code from a writable copy (AURON_APP_DIR); see
    # packaging/macos/auron_mac_launcher.py.
    _EXE_DIR    = Path(os.environ.get("AURON_APP_DIR") or Path(sys.executable).resolve().parent)
    if IS_MAC:
        RUNTIME_DIR = Path.home() / "Library" / "Application Support" / "AURON"
    else:
        RUNTIME_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "AURON"
    # AURON used to be called IRA: reuse the old "IRA" folder (same as
    # core/legacy_name.py, inlined because "Update AURON.bat" runs this file alone).
    if not RUNTIME_DIR.exists() and RUNTIME_DIR.with_name("IRA").is_dir():
        try:
            RUNTIME_DIR.with_name("IRA").rename(RUNTIME_DIR)
        except OSError:
            RUNTIME_DIR = RUNTIME_DIR.with_name("IRA")
    APP_VERSION_FILE = _EXE_DIR / "version.json"
else:
    RUNTIME_DIR = ROOT_DIR / "Runtime"
    APP_VERSION_FILE = APP_DIR / "version.json"
UPDATES_DIR = RUNTIME_DIR / "updates"
STATE_FILE  = RUNTIME_DIR / "auron_version.json"
if not STATE_FILE.exists() and (RUNTIME_DIR / "ira_version.json").exists():
    try:   # written before the rename to AURON
        (RUNTIME_DIR / "ira_version.json").rename(STATE_FILE)
    except OSError:
        pass
UI_SETTINGS = APP_DIR / "core" / "config" / "ui_settings.json"

CHECK_EVERY_S = 30 * 60              # periodic re-check while AURON is open
AUTO_INSTALL_DELAY_S = 30            # countdown on the toast before restarting
AUTO_INSTALL_POSTPONE_S = 30 * 60    # "Not now" waits this long before trying again
AUTO_INSTALL_IDLE_S = 5              # AURON must be quiet this long before restarting
HTTP_TIMEOUT  = 20
USER_AGENT    = "AURON-Updater"
# Optional base64-encoded Ed25519 raw public key (32 bytes) for signed update manifests.
# Set via AURON_UPDATE_PUBKEY or bake in once release signing keys are provisioned.
UPDATE_SIGN_PUBKEY = os.getenv("AURON_UPDATE_PUBKEY", "").strip()


@dataclass
class UpdateInfo:
    sha: str
    version: str                 # "1.0.42", or a short sha when built from a commit
    url: str                     # zip to download
    notes: str = ""
    published: str = ""
    source: str = "release"      # "release" | "commit"
    sha256: str = ""             # expected lowercase hex SHA-256 of the downloaded asset
    signature: str = ""          # optional base64 Ed25519 signature over sha:version:sha256
    staged_dir: Path | None = field(default=None, compare=False)

    @property
    def label(self) -> str:
        return f"v{self.version}" if self.source == "release" else f"build {self.version}"


# ── Settings / installed version ────────────────────────────────────────────

def auto_update_enabled() -> bool:
    if os.getenv("AURON_NO_AUTO_UPDATE"):
        return False
    try:
        data = json.loads(UI_SETTINGS.read_text(encoding="utf-8"))
        return bool(data.get("auto_update", True))
    except Exception:
        return True


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _git_head() -> str:
    """Commit of a git-cloned install, read straight from .git (no git.exe needed)."""
    git = ROOT_DIR / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head
        ref = head.split(" ", 1)[1].strip()
        ref_file = git / ref
        if ref_file.exists():
            return ref_file.read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except Exception:
        pass
    return ""


def is_git_checkout() -> bool:
    """True for a folder cloned with git (a developer copy).

    Such a folder is updated with git. Swapping its files for a downloaded
    build would overwrite work that is not committed yet, so it is skipped.
    """
    return not FROZEN and (ROOT_DIR / ".git").exists()


GIT_CHECKOUT_NOTE = ("This AURON folder is a git checkout, so automatic updates are off; "
                     "update it with git instead.")


def installed_version() -> dict:
    """{"sha": ..., "version": ...}; sha is "" when the build is unknown."""
    paths = (APP_VERSION_FILE,) if FROZEN else (STATE_FILE, APP_VERSION_FILE)
    for path in paths:
        data = _read_json(path)
        sha = data.get("sha") or data.get("commit")
        if sha:
            return {"sha": sha, "version": str(data.get("version", ""))}
    if FROZEN:
        return {"sha": "", "version": ""}
    sha = _git_head()
    return {"sha": sha, "version": sha[:7] if sha else ""}


def installed_label() -> str:
    v = installed_version()
    if not v["version"]:
        return "unknown build"
    return f"v{v['version']}" if "." in v["version"] else f"build {v['version']}"


# ── GitHub ──────────────────────────────────────────────────────────────────

def _get_json(url: str):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _asset(rel: dict, name: str) -> dict | None:
    return next((a for a in rel.get("assets", []) if a.get("name") == name), None)


def latest_build() -> UpdateInfo | None:
    """Newest published build: the latest Release, else the head of main.

    Releases come from ``.github/workflows/build-windows.yml``: tag ``build-N``,
    assets ``AURON-Setup.exe``, ``AURON-portable.zip`` and ``version.json``
    (``{"version": "1.0.N", "commit": "<sha>"}``).
    """
    try:
        rel = _get_json(f"{API}/releases/latest")
        meta_asset = _asset(rel, "version.json")
        meta = _get_json(meta_asset["browser_download_url"]) if meta_asset else {}
        sha = meta.get("commit") or meta.get("sha") or ""
        version = str(meta.get("version") or rel.get("tag_name", "")).lstrip("v")
        if not sha:
            sha = _get_json(f"{API}/commits/{rel['tag_name']}").get("sha", "")
        sha256 = ""
        signature = ""
        sha_map = meta.get("sha256")
        sig_map = meta.get("signatures")
        if FROZEN:
            setup = _asset(rel, SETUP_ASSET)
            url = setup["browser_download_url"] if setup else ""
            if isinstance(sha_map, dict):
                sha256 = str(sha_map.get(SETUP_ASSET, "")).strip().lower()
            elif isinstance(sha_map, str):
                sha256 = sha_map.strip().lower()
            if isinstance(sig_map, dict):
                signature = str(sig_map.get(SETUP_ASSET, "")).strip()
        else:
            url = f"https://codeload.github.com/{REPO}/zip/{sha}"
            if isinstance(sha_map, dict):
                sha256 = str(sha_map.get("source_zip", "")).strip().lower()
            if isinstance(sig_map, dict):
                signature = str(sig_map.get("source_zip", "")).strip()
        if sha and url:
            return UpdateInfo(sha=sha, version=version, url=url,
                              notes=rel.get("body") or "",
                              published=rel.get("published_at", ""),
                              source="release",
                              sha256=sha256,
                              signature=signature)
    except urllib.error.HTTPError as e:
        if e.code != 404:                     # 404 = no releases yet
            raise
    if FROZEN:                                # the packaged app only installs releases
        return None
    c = _get_json(f"{API}/commits/{BRANCH}")
    sha = c["sha"]
    msg = (c.get("commit", {}).get("message") or "").strip()
    return UpdateInfo(
        sha=sha,
        version=sha[:7],
        url=f"https://codeload.github.com/{REPO}/zip/{sha}",
        notes=msg,
        published=c.get("commit", {}).get("committer", {}).get("date", ""),
        source="commit",
    )


def check_for_update() -> UpdateInfo | None:
    """Return the newer build, or None when AURON is up to date."""
    latest = latest_build()
    if latest is None:
        return None
    if latest.sha and latest.sha == installed_version()["sha"]:
        return None
    return latest


# ── Download + stage ────────────────────────────────────────────────────────

def _file_sha256(path: Path) -> str:
    """Compute lowercase hex SHA-256 of a file without loading it all into RAM."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _verify_download(path: Path, info: UpdateInfo) -> None:
    """Verify SHA-256 digest and optional Ed25519 signature of a downloaded update."""
    actual = _file_sha256(path)
    expected = (info.sha256 or "").strip().lower()
    if expected and not hmac.compare_digest(actual, expected):
        path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Update integrity check failed (SHA-256 mismatch: expected {expected[:12]}..., got {actual[:12]}...)."
        )
    if UPDATE_SIGN_PUBKEY:
        if not info.signature:
            path.unlink(missing_ok=True)
            raise RuntimeError("Update refused: missing Ed25519 signature required by AURON_UPDATE_PUBKEY.")
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(UPDATE_SIGN_PUBKEY))
            sig = base64.b64decode(info.signature)
            payload = f"{info.sha}:{info.version}:{actual}".encode("utf-8")
            pub.verify(sig, payload)
        except Exception as e:
            path.unlink(missing_ok=True)
            raise RuntimeError(f"Update signature verification failed: {e}") from e


def _find_install_root(extracted: Path) -> Path:
    """The folder inside the zip that holds Application/ (zips wrap it in one folder)."""
    if (extracted / "Application").is_dir():
        return extracted
    for child in extracted.iterdir():
        if child.is_dir() and (child / "Application").is_dir():
            return child
    raise RuntimeError("Downloaded update does not contain AURON's Application folder.")


def _fetch(url: str, dest: Path, progress: Callable[[float], None] | None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(done / total, 1.0))
    os.replace(tmp, dest)


def download(info: UpdateInfo, progress: Callable[[float], None] | None = None) -> Path:
    """Download ``info`` into Runtime/updates/<sha>/ and return what to install.

    Source install: the unpacked folder that holds Application/.
    Packaged app:   the folder holding AURON-Setup.exe.
    """
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    target = UPDATES_DIR / info.sha[:12]
    meta_file = target / "meta.json"
    meta = _read_json(meta_file)
    if meta.get("staged") and Path(meta["staged"]).exists():
        info.staged_dir = Path(meta["staged"])
        return info.staged_dir
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)

    if FROZEN:
        asset_path = target / SETUP_ASSET
        _fetch(info.url, asset_path, progress)
        try:
            _verify_download(asset_path, info)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        root = target
    else:
        zip_path = target / "update.zip"
        _fetch(info.url, zip_path, progress)
        try:
            _verify_download(zip_path, info)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        extract = target / "files"
        with zipfile.ZipFile(zip_path) as z:
            bad = z.testzip()
            if bad:
                raise RuntimeError(f"Update download is damaged ({bad}).")
            base = extract.resolve()
            for name in z.namelist():                 # refuse paths that escape the folder
                if not (extract / name).resolve().is_relative_to(base):
                    raise RuntimeError("Update zip contains an unsafe path.")
            z.extractall(extract)
        zip_path.unlink(missing_ok=True)
        root = _find_install_root(extract)
        (root / "Application" / "version.json").write_text(json.dumps({
            "version": info.version, "sha": info.sha, "published": info.published,
            "source": info.source,
        }, indent=2), encoding="utf-8")

    meta_file.write_text(json.dumps({
        "sha": info.sha, "version": info.version, "published": info.published,
        "source": info.source, "notes": info.notes[:4000], "staged": str(root),
    }, indent=2), encoding="utf-8")
    info.staged_dir = root
    _cleanup_old_downloads(keep=target)
    return root


def _cleanup_old_downloads(keep: Path) -> None:
    try:
        for p in UPDATES_DIR.iterdir():
            if p.is_dir() and p != keep and not p.name.startswith("backup-"):
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def staged_update() -> UpdateInfo | None:
    """A build that was downloaded earlier and is waiting to be installed."""
    try:
        current = installed_version()["sha"]
        for d in UPDATES_DIR.iterdir():
            meta = _read_json(d / "meta.json")
            staged = Path(meta["staged"]) if meta.get("staged") else None
            if staged and staged.exists() and meta.get("sha") and meta["sha"] != current:
                return UpdateInfo(sha=meta["sha"], version=str(meta.get("version", "")),
                                  url="", notes=meta.get("notes", ""),
                                  published=meta.get("published", ""),
                                  source=meta.get("source", "release"), staged_dir=staged)
    except OSError:
        pass
    return None


# ── Apply (hand-off to the helper) ──────────────────────────────────────────

def _python_for_helper() -> str:
    """pythonw.exe on Windows so the helper never flashes a console."""
    exe = Path(sys.executable)
    venv_py = RUNTIME_DIR / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    for cand in (venv_py / "pythonw.exe", exe.with_name("pythonw.exe"),
                 venv_py / "python.exe", venv_py / "python", exe):
        if os.name != "nt" and cand.suffix == ".exe":
            continue
        if cand.exists():
            return str(cand)
    return sys.executable


def _mac_app_bundle() -> Path | None:
    """The AURON.app this process runs from, or None."""
    for parent in Path(sys.executable).resolve().parents:
        if parent.suffix == ".app":
            return parent
    return None


def _launch_mac_dmg_install(dmg: Path, wait_pid: int, relaunch: bool) -> None:
    """Swap the running AURON.app for the one inside ``dmg`` once AURON has quit.

    A detached shell script waits for AURON to exit, mounts the dmg, replaces the
    app bundle with ``ditto`` (keeps permissions and the code signature), and
    opens it again. If anything fails it opens the dmg in Finder instead, so
    the user can drag AURON to Applications by hand.
    """
    app = _mac_app_bundle()
    if app is None:
        subprocess.Popen(["open", str(dmg)])
        return
    import shlex
    q = shlex.quote
    script = f"""
while kill -0 {int(wait_pid)} 2>/dev/null; do sleep 0.5; done
mnt=$(mktemp -d /tmp/auron-update.XXXXXX)
if hdiutil attach -nobrowse -readonly -mountpoint "$mnt" {q(str(dmg))} >/dev/null \
   && [ -d "$mnt/AURON.app" ] \
   && rm -rf {q(str(app))}.old && mv {q(str(app))} {q(str(app))}.old \
   && ditto "$mnt/AURON.app" {q(str(app))}; then
  rm -rf {q(str(app))}.old
  xattr -dr com.apple.quarantine {q(str(app))} 2>/dev/null
  hdiutil detach "$mnt" -quiet
  {"open " + q(str(app)) if relaunch else ":"}
else
  [ -d {q(str(app))}.old ] && [ ! -d {q(str(app))} ] && mv {q(str(app))}.old {q(str(app))}
  hdiutil detach "$mnt" -quiet 2>/dev/null
  open {q(str(dmg))}
fi
rmdir "$mnt" 2>/dev/null
"""
    subprocess.Popen(["/bin/sh", "-c", script], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def launch_apply(info: UpdateInfo, relaunch: bool = True, wait_pid: int | None = None) -> None:
    """Start the helper that installs ``info`` once AURON (``wait_pid``) has exited."""
    if not info.staged_dir:
        raise RuntimeError("Update has not been downloaded yet.")
    if FROZEN and IS_MAC:
        _launch_mac_dmg_install(info.staged_dir / SETUP_ASSET,
                                wait_pid if wait_pid is not None else os.getpid(), relaunch)
        return
    if FROZEN:
        # Inno Setup waits for / closes AURON itself and restarts it afterwards.
        subprocess.Popen([str(info.staged_dir / SETUP_ASSET), "/SILENT",
                          "/SUPPRESSMSGBOXES", "/NOCANCEL"],
                         creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
        return
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    helper = UPDATES_DIR / "update_apply.py"
    # Run a copy: the helper replaces the install's own copy of itself.
    src_helper = info.staged_dir / "Application" / "core" / "update_apply.py"
    if not src_helper.exists():
        src_helper = Path(__file__).with_name("update_apply.py")
    shutil.copy2(src_helper, helper)
    args = [
        _python_for_helper(), "-I", str(helper),
        "--pid", str(wait_pid if wait_pid is not None else os.getpid()),
        "--src", str(info.staged_dir),
        "--dest", str(ROOT_DIR),
        "--sha", info.sha,
        "--version", info.version,
        "--source", info.source,
        "--cleanup", str(UPDATES_DIR / info.sha[:12]),
    ]
    if relaunch:
        args.append("--relaunch")
    kw: dict = {"cwd": str(UPDATES_DIR), "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = (subprocess.DETACHED_PROCESS
                               | subprocess.CREATE_NEW_PROCESS_GROUP
                               | 0x08000000)            # CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **kw)


def _log(event: str, ok: bool, info: "UpdateInfo | None" = None, detail: str = "") -> None:
    """Add a line to Settings › Updates › history (never raises)."""
    try:
        try:
            from core import update_history
        except ImportError:                          # run as a script by "Update AURON.bat"
            # sys.path[0] is Application/core here, so "core" first resolved to
            # the unrelated Application/core/core folder; forget it and retry.
            sys.modules.pop("core", None)
            sys.path.insert(0, str(APP_DIR))
            from core import update_history
        update_history.record(event, ok, version=info.version if info else "",
                              sha=info.sha if info else "", detail=detail)
    except Exception as e:
        print(f"[Updater] could not log update history: {e}")


def last_result() -> dict:
    """What the helper wrote after the previous update ({} if none)."""
    return _read_json(UPDATES_DIR / "last_result.json")


# ── Automatic install: retry guard ──────────────────────────────────────────

MAX_AUTO_ATTEMPTS = 2


def _auto_attempts_file() -> Path:
    return UPDATES_DIR / "auto_attempts.json"


def auto_install_allowed(sha: str) -> bool:
    """False once AURON has restarted for ``sha`` MAX_AUTO_ATTEMPTS times.

    Stops a restart loop when an update keeps failing to install; the user can
    still press "Restart now", and the update still installs when AURON closes.
    """
    res = last_result()
    if res and not res.get("ok") and res.get("sha") == sha:
        return False
    return int(_read_json(_auto_attempts_file()).get(sha, 0)) < MAX_AUTO_ATTEMPTS


def note_auto_attempt(sha: str) -> None:
    try:
        UPDATES_DIR.mkdir(parents=True, exist_ok=True)
        data = _read_json(_auto_attempts_file())
        _auto_attempts_file().write_text(json.dumps({sha: int(data.get(sha, 0)) + 1}),
                                      encoding="utf-8")
    except OSError:
        pass


# ── Automatic install timing (no Qt, so it can be tested) ───────────────────

class AutoInstallTimer:
    """Decides when a downloaded update restarts AURON on its own.

    ``arm()`` starts a countdown of ``delay`` seconds.  Once it runs out the
    restart waits until AURON has been idle (not speaking or thinking) for
    ``idle_s`` seconds, so it never cuts off an answer.  ``postpone()`` (the
    "Not now" button) pushes the countdown ``postpone_s`` seconds later.

    ``tick(now, busy)`` returns ``"wait"``, ``"busy"`` (countdown over, waiting
    for AURON to go quiet) or ``"install"``.  ``remaining(now)`` is the
    countdown left, for the toast.
    """

    def __init__(self, delay: float = AUTO_INSTALL_DELAY_S,
                 postpone_s: float = AUTO_INSTALL_POSTPONE_S,
                 idle_s: float = AUTO_INSTALL_IDLE_S):
        self.delay = delay
        self.postpone_s = postpone_s
        self.idle_s = idle_s
        self.due: float | None = None
        self._quiet_since: float | None = None

    @property
    def armed(self) -> bool:
        return self.due is not None

    def arm(self, now: float) -> None:
        self.due = now + self.delay
        self._quiet_since = None

    def postpone(self, now: float) -> None:
        self.due = now + self.postpone_s
        self._quiet_since = None

    def cancel(self) -> None:
        self.due = None
        self._quiet_since = None

    def remaining(self, now: float) -> int:
        return 0 if self.due is None else max(0, int(round(self.due - now)))

    def tick(self, now: float, busy: bool) -> str:
        if self.due is None or now < self.due:
            return "wait"
        if busy:
            self._quiet_since = None
            return "busy"
        if self._quiet_since is None:
            self._quiet_since = now
        if now - self._quiet_since >= self.idle_s:
            self.cancel()
            return "install"
        return "busy"


# ── Background service used by the UI ───────────────────────────────────────

class UpdateService:
    """Checks on launch and every 30 minutes, downloads quietly, then tells the UI.

    ``on_event(kind, info, extra)`` is called from a worker thread with kind in
    ``"available" | "progress" | "ready" | "error" | "uptodate"``.
    """

    def __init__(self, on_event: Callable[[str, UpdateInfo | None, object], None]):
        self._on_event = on_event
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.ready: UpdateInfo | None = None

    def start(self, first_delay: float = 20.0) -> None:
        threading.Thread(target=self._loop, args=(first_delay,), daemon=True,
                         name="AURON-Updater").start()

    def stop(self) -> None:
        self._stop.set()

    def check_now(self, manual: bool = False) -> None:
        threading.Thread(target=self._check, args=(manual,), daemon=True,
                         name="AURON-UpdateCheck").start()

    def _loop(self, first_delay: float) -> None:
        if self._stop.wait(first_delay):
            return
        while not self._stop.is_set():
            if auto_update_enabled():
                self._check(manual=False)
            if self._stop.wait(CHECK_EVERY_S):
                return

    def _check(self, manual: bool) -> None:
        if is_git_checkout():
            print(f"[Updater] {GIT_CHECKOUT_NOTE}")
            if manual:
                self._on_event("uptodate", None, installed_label())
            return
        if not self._lock.acquire(blocking=False):
            return
        download_failed = False
        try:
            staged = staged_update()
            info = staged or check_for_update()
            if info is None:
                _log("check", True, detail=f"up to date ({installed_label()})")
                if manual:
                    self._on_event("uptodate", None, installed_label())
                return
            if self.ready and self.ready.sha == info.sha:
                if manual:
                    self._on_event("ready", self.ready, None)
                return
            if not info.staged_dir:
                _log("check", True, info, f"new {info.label} found")
                self._on_event("available", info, None)
                try:
                    download(info, lambda f: self._on_event("progress", info, f))
                except Exception as e:
                    _log("download", False, info, str(e))
                    download_failed = True
                    raise
                _log("download", True, info, "ready to install")
            self.ready = info
            self._on_event("ready", info, None)
        except Exception as e:                      # offline, rate-limited, disk full...
            print(f"[Updater] check failed: {e}")
            if not download_failed:
                _log("check", False, detail=str(e)[:200])
            if manual:
                self._on_event("error", None, str(e))
        finally:
            self._lock.release()

    def apply_on_exit(self) -> None:
        """Install a downloaded update after AURON closes, without relaunching."""
        if self.ready and auto_update_enabled() and not is_git_checkout():
            try:
                launch_apply(self.ready, relaunch=False)
            except Exception as e:
                print(f"[Updater] could not hand off update: {e}")


# ── Command line: "Update AURON.bat" ──────────────────────────────────────────

def _cli(argv: list[str]) -> int:
    print(f"AURON updater  (installed: {installed_label()})")
    if is_git_checkout() and "--force" not in argv:
        print(GIT_CHECKOUT_NOTE)
        print("To replace this folder with the newest build anyway, add --force.")
        return 0
    try:
        info = check_for_update()
    except Exception as e:
        print(f"Could not reach GitHub: {e}")
        _log("check", False, detail=str(e)[:200])
        return 1
    if info is None:
        print("AURON is already up to date.")
        _log("check", True, detail=f"up to date ({installed_label()})")
        return 0
    _log("check", True, info, f"new {info.label} found")
    print(f"New {info.label} found. Downloading...")
    last = [-1]

    def _p(f: float) -> None:
        pct = int(f * 100)
        if pct // 10 != last[0]:
            last[0] = pct // 10
            print(f"  {pct}%")
    try:
        download(info, _p)
    except Exception as e:
        _log("download", False, info, str(e))
        raise
    _log("download", True, info, "ready to install")
    relaunch = "--no-relaunch" not in argv
    # Nothing to wait for: pass our own pid, which exits right after this.
    launch_apply(info, relaunch=relaunch, wait_pid=os.getpid())
    print("Installing the update now. AURON will start when it is done"
          if relaunch else "Installing the update now.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
