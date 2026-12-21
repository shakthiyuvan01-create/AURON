"""
dashboard/server.py: AURON's phone remote, a small web app on the home Wi-Fi.

It only runs while Settings > Remote > Phone remote is switched on.

Pairing
  * The desktop shows a QR code for  http://<pc>:<port>/auto-login?key=ABC123.
    The key is good for one sign-in within ten minutes. The page posts it with
    JavaScript, so a chat app that previews the link cannot use it up.
  * A signed-in phone gets a bearer token for this run and a device token it
    keeps, so it reconnects after AURON restarts without a new QR code.

Commands from the phone are AES-256-CBC encrypted with a key derived from the
pairing key (app.html derives the same key with CryptoJS).
"""

import asyncio
import base64
import hashlib
import ipaddress
import json
import re
import secrets
import socket
import string
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import uvicorn
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
    _DEPS_OK = True
except ImportError:
    _DEPS_OK = False

try:                                           # needed only for phone uploads
    import python_multipart  # noqa: F401
    _UPLOAD_OK = True
except Exception:
    try:
        import multipart  # noqa: F401
        _UPLOAD_OK = True
    except Exception:
        _UPLOAD_OK = False

STATIC_DIR = Path(__file__).resolve().parent / "static"
PORTS = range(8000, 8011)
PORT = PORTS.start
MAX_UPLOAD_MB = 500
FIREWALL_RULE = "AURON Phone Remote"
KEY_LIFETIME_S = 600
_AES_SALT = b"AURON-DASHBOARD-v1"              # app.html uses the same text
_KEY_ALPHABET = "".join(c for c in string.ascii_uppercase + string.digits if c not in "OIL01")
_UNSAFE = re.compile(r"[^A-Za-z0-9._ ()\-]+")


def _data_dir() -> Path:
    from core.app_paths import data_dir
    return data_dir()


def _uploads_dir() -> Path:
    for folder in (Path.home() / "Downloads" / "AURON Uploads",
                   Path.home() / "Documents" / "AURON Uploads",
                   _data_dir() / "uploads"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        except OSError:
            continue
    return _data_dir() / "uploads"


UPLOADS_DIR = _uploads_dir()


def _devices_file() -> Path:
    """Paired phones, kept in the user's AppData so they reconnect after a restart."""
    return _data_dir() / "remote_devices.json"


# ── crypto ───────────────────────────────────────────────────────────────────

def _derive_key(pairing_key: str) -> bytes:
    return hashlib.sha256(pairing_key.encode("utf-8") + _AES_SALT).digest()


def _decrypt(key: bytes, blob_b64: str) -> str:
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    blob = base64.b64decode(blob_b64)
    decryptor = Cipher(algorithms.AES(key), modes.CBC(blob[:16])).decryptor()
    padded = decryptor.update(blob[16:]) + decryptor.finalize()
    unpad = padding.PKCS7(128).unpadder()
    return (unpad.update(padded) + unpad.finalize()).decode("utf-8")


# ── network ──────────────────────────────────────────────────────────────────

def _is_lan(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.version == 4 and addr.is_private and not (addr.is_loopback or addr.is_link_local)


def _lan_rank(ip: str) -> int:
    """Home routers use 192.168/16 and 10/8; 172.16/12 is usually WSL, Docker or Hyper-V."""
    for rank, prefix in enumerate(("192.168.", "10.", "172.")):
        if ip.startswith(prefix):
            return rank
    return 3


def _local_ip() -> str:
    """The PC's address on the home network (no internet needed)."""
    found: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))     # sends nothing; picks the default route
            ip = probe.getsockname()[0]
            if _is_lan(ip):
                found.append(ip)
    except OSError:
        pass
    try:
        found += [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2]
                  if _is_lan(ip) and ip not in found]
    except OSError:
        pass
    if not found:
        return "127.0.0.1"
    best = min(found, key=_lan_rank)
    return best if _lan_rank(best) < _lan_rank(found[0]) else found[0]


def _listen() -> "socket.socket | None":
    for port in PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform != "win32":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            sock.listen(64)
            sock.setblocking(False)
            return sock
        except OSError:
            sock.close()
    return None


def _netsh_rule_exists() -> bool:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
                         capture_output=True, text=True, timeout=10, creationflags=flags)
    return out.returncode == 0 and FIREWALL_RULE in (out.stdout or "")


def ensure_firewall_rule() -> str:
    """Windows: ask once (UAC) to let phones on the Wi-Fi reach the remote ports.

    Only called after the user switches the phone remote on and opens it.
    Returns "ok", "added", "declined", "skipped" or "error: ...".
    """
    if sys.platform != "win32":
        return "skipped"
    try:
        if _netsh_rule_exists():
            return "ok"
        rule = (f'advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in action=allow '
                f'protocol=TCP localport={PORTS.start}-{PORTS.stop - 1} profile=private,domain')
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Start-Process netsh -Verb RunAs -WindowStyle Hidden -Wait -ArgumentList '{rule}'"],
                       capture_output=True, text=True, timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "added" if _netsh_rule_exists() else "declined"
    except Exception as exc:
        return f"error: {exc}"


def ensure_firewall_rule_async(on_done=None) -> None:
    def work():
        result = ensure_firewall_rule()
        if on_done:
            try:
                on_done(result)
            except Exception:
                pass
    threading.Thread(target=work, daemon=True, name="AURON-Firewall").start()


def _safe_name(name: str) -> str:
    cleaned = _UNSAFE.sub("_", Path(name or "file").name).strip(" .")
    return (cleaned or "file")[:150]


# ── pairing state ────────────────────────────────────────────────────────────

class _Pairing:
    def __init__(self, devices_path: Path):
        self.devices_path = devices_path
        self.one_time: dict[str, float] = {}         # pairing key -> expiry
        self.sessions: dict[str, bytes] = {}         # bearer token -> AES key
        self.devices: dict[str, dict] = self._load()

    def _load(self) -> dict:
        try:
            raw = json.loads(self.devices_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {tok: info for tok, info in raw.items() if isinstance(info, dict) and info.get("key")}

    def _save(self) -> None:
        try:
            self.devices_path.parent.mkdir(parents=True, exist_ok=True)
            self.devices_path.write_text(json.dumps(self.devices), encoding="utf-8")
        except OSError as exc:
            print(f"[Remote] Could not remember paired phones: {exc}")

    def make_key(self) -> str:
        now = time.time()
        self.one_time = {k: t for k, t in self.one_time.items() if t > now}
        key = "".join(secrets.choice(_KEY_ALPHABET) for _ in range(6))
        self.one_time[key] = now + KEY_LIFETIME_S
        return key

    def _session(self, pairing_key: str) -> str:
        token = secrets.token_urlsafe(32)
        self.sessions[token] = _derive_key(pairing_key)
        return token

    def sign_in(self, key: str) -> dict | None:
        key = key.strip().upper()
        if self.one_time.pop(key, 0) <= time.time():
            return None
        device = secrets.token_urlsafe(32)
        self.devices[device] = {"key": key, "paired": time.time()}
        self._save()
        return {"token": self._session(key), "key": key, "device_token": device}

    def reconnect(self, device: str) -> dict | None:
        info = self.devices.get(device.strip()) if device else None
        if not info:
            return None
        return {"token": self._session(info["key"]), "key": info["key"]}

    def forget(self) -> None:
        self.devices.clear()
        self._save()

    def valid(self, token: str) -> bool:
        return bool(token) and token in self.sessions

    def open(self, token: str, blob: str) -> str | None:
        key = self.sessions.get(token)
        if key is None:
            return None
        try:
            return _decrypt(key, blob)
        except Exception:
            return None


# ── server ───────────────────────────────────────────────────────────────────

class DashboardServer:
    """Phone remote web app. Create it, then await serve(); stop() ends it."""

    def __init__(self):
        if not _DEPS_OK:
            raise RuntimeError("The phone remote needs fastapi, uvicorn and cryptography.")
        self._ip = _local_ip()
        self._sock = _listen()
        self.port = self._sock.getsockname()[1] if self._sock else PORT
        self.error: str | None = None if self._sock else (
            f"Ports {PORTS.start}-{PORTS.stop - 1} are all in use.")
        self.running = False
        self._pairing = _Pairing(_devices_file())
        self._uploads_dir = UPLOADS_DIR
        self._command_queue: asyncio.Queue = asyncio.Queue()
        self._clients: set = set()
        self._history: list[dict] = []
        self._on_wake = None
        self._on_connect = None
        self._uvicorn = None
        self._pages = {name: (STATIC_DIR / f"{name}.html").read_text(encoding="utf-8")
                       for name in ("login", "app", "auto-login")}
        self.app = self._routes()

    # Compatibility with code and tests that look at the pending keys.
    @property
    def _pending_keys(self) -> dict:
        return self._pairing.one_time

    # ── desktop side ──────────────────────────────────────────────────────

    def new_key(self, expiry_secs: int = KEY_LIFETIME_S) -> str:
        key = self._pairing.make_key()
        self._pairing.one_time[key] = time.time() + expiry_secs
        ip = _local_ip()                       # the Wi-Fi may have changed
        if ip != "127.0.0.1":
            self._ip = ip
        return key

    def get_url(self) -> str:
        return f"http://{self._ip}:{self.port}"

    def get_manual_url(self) -> str:
        return self.get_url()

    def get_auto_login_url(self, key: str) -> str:
        return f"{self.get_url()}/auto-login?key={key}"

    def status_text(self) -> str:
        if self.error:
            return self.error
        if self._ip == "127.0.0.1":
            return "No Wi-Fi network found. Connect this PC to Wi-Fi first."
        return "Phone must be on the same Wi-Fi as this PC."

    def forget_devices(self) -> None:
        self._pairing.forget()

    def set_wake_callback(self, fn) -> None:
        self._on_wake = fn

    def set_connect_callback(self, fn) -> None:
        self._on_connect = fn

    def _call(self, fn) -> None:
        if fn:
            try:
                fn()
            except Exception as exc:
                print(f"[Remote] callback failed: {exc}")

    async def broadcast(self, message: dict) -> None:
        self._history = (self._history + [message])[-300:]
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                self._clients.discard(ws)

    async def _command(self, text: str) -> None:
        text = (text or "").strip()
        if text:
            await self._command_queue.put(text)
            self._call(self._on_wake)

    # ── web side ──────────────────────────────────────────────────────────

    def _routes(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        fresh = {"Cache-Control": "no-store"}

        def token_of(req) -> str:
            header = req.headers.get("authorization", "")
            token = header[7:].strip() if header.lower().startswith("bearer ") else ""
            return token or req.query_params.get("token", "").strip()

        def denied():
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        async def body(req) -> dict:
            try:
                data = await req.json()
                return data if isinstance(data, dict) else {}
            except Exception:
                return {}

        def page(name: str, **subs) -> HTMLResponse:
            html = self._pages[name]
            for marker, value in subs.items():
                html = html.replace(marker, value)
            return HTMLResponse(html, headers=fresh)

        @app.get("/")
        async def home():
            return page("app", __IP__=self._ip, __PORT__=str(self.port))

        @app.get("/login")
        async def login_page():
            return page("login")

        @app.get("/auto-login")
        async def auto_login_page():
            return page("auto-login")

        @app.get("/health")
        async def health():
            return JSONResponse({"ok": True, "app": "AURON"}, headers=fresh)

        @app.get("/static/crypto.js")
        async def crypto_js():
            return FileResponse(str(STATIC_DIR / "crypto-js.min.js"), media_type="application/javascript")

        @app.get("/favicon.ico")
        async def favicon():
            return FileResponse(str(STATIC_DIR / "favicon.svg"), media_type="image/svg+xml")

        @app.post("/login")
        async def login(req: Request):
            result = self._pairing.sign_in(str((await body(req)).get("pin", "")))
            if not result:
                return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                    status_code=401, headers=fresh)
            self._call(self._on_connect)
            asyncio.create_task(self.broadcast({"type": "sys", "text": "Remote connection established."}))
            return JSONResponse({"ok": True, **result}, headers=fresh)

        @app.post("/api/device-login")
        async def device_login(req: Request):
            result = self._pairing.reconnect(str((await body(req)).get("device_token", "")))
            if not result:
                return JSONResponse({"ok": False, "error": "Phone not paired"},
                                    status_code=401, headers=fresh)
            self._call(self._on_connect)
            return JSONResponse({"ok": True, **result}, headers=fresh)

        @app.post("/api/command")
        async def command(req: Request):
            token = token_of(req)
            if not self._pairing.valid(token):
                return denied()
            data = await body(req)
            if data.get("enc"):
                text = self._pairing.open(token, data["enc"])
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            else:
                text = str(data.get("text") or "")
            await self._command(text)
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def wake(req: Request):
            if not self._pairing.valid(token_of(req)):
                return denied()
            self._call(self._on_wake)
            await self.broadcast({"type": "status", "state": "active"})
            return JSONResponse({"ok": True})

        if _UPLOAD_OK:
            from fastapi import File, UploadFile

            @app.post("/api/upload")
            async def upload(req: Request, file: UploadFile = File(...)):
                if not self._pairing.valid(token_of(req)):
                    return denied()
                target = self._uploads_dir / _safe_name(file.filename)
                n = 1
                while target.exists():
                    target = target.with_name(f"{Path(_safe_name(file.filename)).stem} ({n})"
                                              f"{Path(file.filename or '').suffix}")
                    n += 1
                written, limit = 0, MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(target, "wb") as out:
                        while chunk := await file.read(1 << 20):
                            written += len(chunk)
                            if written > limit:
                                raise ValueError(f"File is over {MAX_UPLOAD_MB} MB")
                            out.write(chunk)
                except Exception as exc:
                    target.unlink(missing_ok=True)
                    return JSONResponse({"error": str(exc)}, status_code=400)
                await self.broadcast({"type": "file_received", "name": target.name, "size": written})
                await self._command(
                    f"[FILE_UPLOADED] path={target} | name={target.name} | size={written} bytes | "
                    f"Briefly tell the user the file '{target.name}' arrived from their phone "
                    f"and ask what they'd like to do with it.")
                return JSONResponse({"ok": True, "name": target.name, "size": written})
        else:
            @app.post("/api/upload")
            async def upload_unavailable():
                return JSONResponse({"error": "Uploads are not available in this build."}, status_code=501)

        @app.get("/uploads/{name}")
        async def download(name: str, req: Request):
            if not self._pairing.valid(token_of(req)):
                return denied()
            folder = self._uploads_dir.resolve()
            path = (folder / _safe_name(name)).resolve()
            if path.parent != folder or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=path.name)

        @app.websocket("/ws")
        async def live(ws: WebSocket, token: str = ""):
            await ws.accept()
            token = token.strip()
            if not self._pairing.valid(token):
                await ws.close(code=4001)          # the phone signs in again
                return
            self._clients.add(ws)
            try:
                for message in self._history[-50:]:
                    await ws.send_json(message)
                while True:
                    data = await ws.receive_json()
                    kind = data.get("type")
                    if kind == "ping":
                        await ws.send_json({"type": "pong"})
                    elif kind == "command":
                        text = (self._pairing.open(token, data["enc"]) if data.get("enc")
                                else data.get("text"))
                        await self._command(text or "")
            except (WebSocketDisconnect, RuntimeError):
                pass
            except Exception:
                pass
            finally:
                self._clients.discard(ws)

        return app

    async def serve(self) -> None:
        if not self._sock:
            print(f"[Remote] {self.error}")
            return
        self._uvicorn = uvicorn.Server(uvicorn.Config(self.app, log_level="warning", ws="auto"))
        self._uvicorn.install_signal_handlers = lambda: None   # leave Ctrl+C to AURON
        self.running = True
        print(f"[Remote] Phone remote at {self.get_url()}")
        try:
            await self._uvicorn.serve(sockets=[self._sock])
        except Exception as exc:
            self.error = f"Phone remote stopped: {exc}"
            print(f"[Remote] {self.error}")
        finally:
            self.running = False

    def stop(self) -> None:
        """Stop serving and free the port (Phone remote switched off)."""
        if self._uvicorn is not None:
            self._uvicorn.should_exit = True
        for ws in list(self._clients):
            self._clients.discard(ws)
        sock, self._sock = self._sock, None
        if sock is not None and not self.running:
            try:
                sock.close()
            except OSError:
                pass
