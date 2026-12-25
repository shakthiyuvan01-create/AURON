"""
dashboard/server.py — AURON phone remote (local HTTP dashboard)

Plain HTTP on the local Wi-Fi (port 8000, or the next free port up to 8010).
Security at the application layer: one-time 6-character keys, bearer tokens,
and AES-256-CBC for commands with a session-key-derived key.

Flow:
  1. Settings → Remote → OPEN REMOTE CONTROL makes a one-time key and a QR.
  2. The QR opens  http://<pc-ip>:<port>/auto-login?key=XXXXXX  on the phone.
     That page logs in with JavaScript (so link previewers can't burn the key),
     remembers the phone, and opens the remote.
  3. The phone stays paired: next time, http://<pc-ip>:<port> reconnects on its
     own, even after AURON restarts.
"""

import asyncio
import base64
import hashlib
import hmac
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

_DEPS_OK = False
try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

# python-multipart is needed for file uploads — optional dependency
_UPLOAD_OK = False
try:
    import python_multipart  # noqa: F401
    _UPLOAD_OK = True
except Exception:
    try:
        import multipart  # noqa: F401  (older python-multipart)
        _UPLOAD_OK = True
    except Exception:
        pass

BASE_DIR      = Path(__file__).resolve().parent.parent
STATIC_DIR    = Path(__file__).parent / "static"
PORT          = 8000                  # first port tried
PORT_RANGE    = range(8000, 8011)     # fallbacks when 8000 is taken
MAX_UPLOAD_MB = 500
FIREWALL_RULE = "AURON Phone Remote"


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "AURON Uploads",
        Path.home() / "Documents" / "AURON Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()


def _devices_file() -> Path:
    """Where paired phones are remembered, so they reconnect after a restart."""
    try:
        from core.user_paths import get_user_data_dir
        return get_user_data_dir() / "remote_devices.json"
    except Exception:
        return BASE_DIR / "core" / "config" / "remote_devices.json"


_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

# ── AES-256-CBC ───────────────────────────────────────────────────────────────
_AES_SALT = b'AURON-DASHBOARD-v1'   # app.html uses the same salt


def _derive_key(session_key: str) -> bytes:
    """SHA-256(sessionKey‖salt) → 32-byte AES-256 key."""
    return hashlib.sha256(session_key.encode('utf-8') + _AES_SALT).digest()


def _decrypt_cbc(aes_key: bytes, enc_b64: str) -> str:
    """Decrypt base64(IV[16] ‖ ciphertext) with AES-256-CBC + PKCS7."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding as sym_pad
    raw      = base64.b64decode(enc_b64)
    iv, ct   = raw[:16], raw[16:]
    dec      = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
    padded   = dec.update(ct) + dec.finalize()
    unpadder = sym_pad.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode('utf-8')


# ── CryptoJS (shipped in static/, CDN only as a last resort) ─────────────────
_CRYPTOJS_CDN  = ("https://cdnjs.cloudflare.com/ajax/libs/"
                  "crypto-js/4.2.0/crypto-js.min.js")
_CRYPTOJS_FILE = STATIC_DIR / "crypto-js.min.js"


# ── network helpers ───────────────────────────────────────────────────────────

def _is_lan(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local


def _lan_rank(ip: str) -> int:
    """Lower is better: home Wi-Fi ranges first, VM/Docker-style ranges last."""
    if ip.startswith("192.168."):
        return 0
    if ip.startswith("10."):
        return 1
    if ip.startswith("172."):
        return 2
    return 3


def _candidate_ips() -> list[str]:
    ips: list[str] = []
    # The address used for the default route — normally the Wi-Fi/Ethernet one.
    # UDP connect sends no packets, so this works offline too.
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1", "10.255.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if _is_lan(ip) and ip not in ips:
                ips.append(ip)
                break
        except Exception:
            pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if _is_lan(ip) and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


def _local_ip() -> str:
    """Best LAN-facing IPv4 address for the phone to reach, no internet required."""
    ips = _candidate_ips()
    if not ips:
        return "127.0.0.1"
    first = ips[0]
    # Keep the default-route address unless it looks like a virtual adapter
    # (e.g. 172.x from WSL/Hyper-V) and a home-network address exists.
    best = min(ips, key=_lan_rank)
    return best if _lan_rank(best) < _lan_rank(first) else first


def _bind_socket() -> "socket.socket | None":
    """Bind the first free port in PORT_RANGE on all interfaces."""
    for port in PORT_RANGE:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform != "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", port))
            s.listen(64)
            s.setblocking(False)
            return s
        except OSError:
            s.close()
    return None


def ensure_firewall_rule() -> str:
    """Windows: allow phones on the Wi-Fi to reach AURON's remote port.

    Windows Firewall silently blocks incoming connections when its first-run
    prompt was dismissed or the Wi-Fi is marked "Public". This adds one inbound
    rule for the remote ports (one admin prompt, only once). Returns a short
    status: "ok", "added", "declined", "skipped" or an error text.
    """
    if sys.platform != "win32":
        return "skipped"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, text=True, timeout=10, creationflags=flags,
        )
        if r.returncode == 0 and FIREWALL_RULE in (r.stdout or ""):
            return "ok"
        ports = f"{PORT_RANGE.start}-{PORT_RANGE.stop - 1}"
        args = (f'advfirewall firewall add rule name="{FIREWALL_RULE}" dir=in '
                f'action=allow protocol=TCP localport={ports} profile=any')
        ps = ("Start-Process -FilePath netsh -Verb RunAs -WindowStyle Hidden -Wait "
              f"-ArgumentList '{args}'")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, timeout=120, creationflags=flags)
        r = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={FIREWALL_RULE}"],
            capture_output=True, text=True, timeout=10, creationflags=flags,
        )
        return "added" if (r.returncode == 0 and FIREWALL_RULE in (r.stdout or "")) else "declined"
    except Exception as e:
        return f"error: {e}"


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


_SAFE_NAME = re.compile(r'[^A-Za-z0-9._ ()\-]+')


def _safe_filename(name: str) -> str:
    name = Path(name or "file").name
    name = _SAFE_NAME.sub("_", name).strip(" .") or "file"
    return name[:150]


# ── DashboardServer ───────────────────────────────────────────────────────────

class DashboardServer:

    def __init__(self):
        if not _DEPS_OK:
            raise RuntimeError(
                'Phone remote needs: pip install fastapi "uvicorn[standard]" cryptography'
            )
        self._ip                          = _local_ip()
        self._sock                        = _bind_socket()
        self.port                         = self._sock.getsockname()[1] if self._sock else PORT
        self.running                      = False
        self.error: str | None            = None if self._sock else (
            f"Ports {PORT_RANGE.start}-{PORT_RANGE.stop - 1} are all in use.")
        self._tokens: set[str]            = set()
        self._token_keys: dict[str, str]  = {}   # auth_token → session_key
        self._aes_cache:  dict[str, bytes]= {}   # session_key → AES bytes
        self._clients: set = set()
        self._history: list[dict]         = []
        self._command_queue               = asyncio.Queue()
        self._wake_callback               = None
        self._connect_callback            = None
        self._pending_keys: dict[str, float] = {}
        self._login_failures: dict[str, list[float]] = {}
        self._devices_path                = _devices_file()
        self._device_sessions: dict[str, dict] = self._load_devices()
        self._uploads_dir                 = UPLOADS_DIR
        self._login_html                  = _read("login.html")
        self._app_html                    = _read("app.html")
        self._auto_html                   = _read("auto-login.html")
        self.app                          = self._build_app()

    # ── paired phones ─────────────────────────────────────────────────────

    def _load_devices(self) -> dict:
        try:
            data = json.loads(self._devices_path.read_text(encoding="utf-8"))
            return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("key")}
        except Exception:
            return {}

    def _save_devices(self) -> None:
        try:
            self._devices_path.parent.mkdir(parents=True, exist_ok=True)
            self._devices_path.write_text(json.dumps(self._device_sessions), encoding="utf-8")
        except Exception as e:
            print(f"[Dashboard] Could not save paired phones: {e}")

    def forget_devices(self) -> None:
        self._device_sessions.clear()
        self._save_devices()

    def _issue_token(self, session_key: str) -> str:
        tok = secrets.token_urlsafe(32)
        self._tokens.add(tok)
        self._token_keys[tok] = session_key
        self._aes_key(session_key)
        return tok

    # ── one-time key management ───────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(6))
        self._pending_keys[key] = now + expiry_secs
        # Wi-Fi may have changed since AURON started.
        ip = _local_ip()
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
        """One line for the desktop: what the phone needs, or what's wrong."""
        if self.error:
            return self.error
        if self._ip == "127.0.0.1":
            return "No Wi-Fi network found. Connect this PC to Wi-Fi first."
        return "Phone must be on the same Wi-Fi as this PC."

    def _aes_key(self, session_key: str) -> bytes:
        if session_key not in self._aes_cache:
            self._aes_cache[session_key] = _derive_key(session_key)
        return self._aes_cache[session_key]

    def _decrypt(self, token: str, enc_b64: str) -> str | None:
        sk = self._token_keys.get(token)
        if not sk:
            return None
        try:
            return _decrypt_cbc(self._aes_key(sk), enc_b64)
        except Exception:
            return None

    # ── callbacks ────────────────────────────────────────────────────────

    def set_wake_callback(self, fn) -> None:
        self._wake_callback = fn

    def set_connect_callback(self, fn) -> None:
        self._connect_callback = fn

    def _connected(self) -> None:
        if self._connect_callback:
            try:
                self._connect_callback()
            except Exception as e:
                print(f"[Dashboard] connect callback failed: {e}")

    # ── broadcast ────────────────────────────────────────────────────────

    async def broadcast(self, msg: dict) -> None:
        self._history.append(msg)
        if len(self._history) > 300:
            self._history = self._history[-300:]
        dead = set()
        for ws in list(self._clients):
            try:
                await ws.send_json(msg)
            except Exception:
                dead.add(ws)
        self._clients -= dead

    async def _queue_command(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        await self._command_queue.put(text)
        if self._wake_callback:
            try:
                self._wake_callback()
            except Exception:
                pass

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        def _token_of(req: Request) -> str:
            tok = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
            return tok or req.query_params.get("token", "").strip()

        def _auth(req: Request) -> bool:
            tok = _token_of(req)
            if not tok:
                return False
            return any(hmac.compare_digest(tok, valid) for valid in list(self._tokens))

        def _client_ip(req: Request) -> str:
            return req.client.host if req.client and req.client.host else "unknown"

        def _is_rate_limited(ip: str, now: float) -> bool:
            recent = [t for t in self._login_failures.get(ip, ()) if now - t < 60.0]
            if recent:
                self._login_failures[ip] = recent
            else:
                self._login_failures.pop(ip, None)
            return len(recent) >= 8

        def _record_login_failure(ip: str, now: float) -> None:
            recent = [t for t in self._login_failures.get(ip, ()) if now - t < 60.0]
            recent.append(now)
            self._login_failures[ip] = recent

        no_store = {"Cache-Control": "no-store"}

        @app.get("/static/crypto.js")
        async def serve_crypto():
            if _CRYPTOJS_FILE.exists():
                return FileResponse(str(_CRYPTOJS_FILE), media_type="application/javascript")
            return RedirectResponse(_CRYPTOJS_CDN)

        @app.get("/health")
        async def health():
            return JSONResponse({"ok": True, "app": "AURON"}, headers=no_store)

        @app.get("/favicon.ico")
        async def favicon():
            icon = STATIC_DIR / "favicon.svg"
            if icon.exists():
                return FileResponse(str(icon), media_type="image/svg+xml")
            return JSONResponse({}, status_code=404)

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(self._login_html, headers=no_store)

        @app.get("/auto-login", response_class=HTMLResponse)
        async def auto_login_page():
            # The key is read by the page's JavaScript and posted to /login, so
            # a QR app or chat app that previews the link can't use it up.
            return HTMLResponse(self._auto_html, headers=no_store)

        @app.get("/", response_class=HTMLResponse)
        async def index():
            html = (self._app_html
                    .replace("__IP__", self._ip)
                    .replace("__PORT__", str(self.port)))
            return HTMLResponse(html, headers=no_store)

        @app.post("/login")
        async def login(req: Request):
            now = time.time()
            ip = _client_ip(req)
            if _is_rate_limited(ip, now):
                return JSONResponse({"ok": False, "error": "Too many attempts. Try again in a minute."},
                                    status_code=429, headers=no_store)
            try:
                body = await req.json()
            except Exception:
                body = {}
            entered = str(body.get("pin", "")).strip().upper()
            if entered in self._pending_keys and self._pending_keys[entered] > now:
                del self._pending_keys[entered]          # one-time use
                self._login_failures.pop(ip, None)
                tok = self._issue_token(entered)
                device_token = secrets.token_urlsafe(32)
                self._device_sessions[device_token] = {"key": entered, "paired": now}
                self._save_devices()
                self._connected()
                asyncio.create_task(self.broadcast(
                    {"type": "sys", "text": "Remote connection established."}
                ))
                return JSONResponse({"ok": True, "token": tok, "key": entered,
                                     "device_token": device_token}, headers=no_store)
            _record_login_failure(ip, now)
            return JSONResponse({"ok": False, "error": "Invalid or expired key"},
                                status_code=401, headers=no_store)

        @app.post("/api/device-login")
        async def device_login(req: Request):
            now = time.time()
            ip = _client_ip(req)
            if _is_rate_limited(ip, now):
                return JSONResponse({"ok": False, "error": "Too many attempts. Try again in a minute."},
                                    status_code=429, headers=no_store)
            try:
                body = await req.json()
            except Exception:
                body = {}
            dev = str(body.get("device_token", "")).strip()
            sess = self._device_sessions.get(dev) if dev else None
            if not sess:
                _record_login_failure(ip, now)
                return JSONResponse({"ok": False, "error": "Phone not paired"},
                                    status_code=401, headers=no_store)
            self._login_failures.pop(ip, None)
            tok = self._issue_token(sess["key"])
            self._connected()
            return JSONResponse({"ok": True, "token": tok, "key": sess["key"]},
                                headers=no_store)

        @app.post("/api/command")
        async def command(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            try:
                body = await req.json()
            except Exception:
                body = {}
            tok = _token_of(req)
            enc = body.get("enc", "")
            if enc:
                text = self._decrypt(tok, enc)
                if text is None:
                    return JSONResponse({"error": "Decryption failed"}, status_code=400)
            elif tok in self._token_keys:
                return JSONResponse({"error": "Encrypted payload required"}, status_code=400)
            else:
                text = (body.get("text") or "").strip()
            await self._queue_command(text)
            return JSONResponse({"ok": True})

        @app.post("/api/wake")
        async def wake(req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            if self._wake_callback:
                try:
                    self._wake_callback()
                except Exception:
                    pass
            await self.broadcast({"type": "status", "state": "active"})
            return JSONResponse({"ok": True})

        if _UPLOAD_OK:
            from fastapi import UploadFile, File as FastAPIFile

            @app.post("/api/upload")
            async def upload(req: Request, file: UploadFile = FastAPIFile(...)):
                if not _auth(req):
                    return JSONResponse({"error": "Unauthorized"}, status_code=401)
                name = _safe_filename(file.filename)
                dest = self._uploads_dir / name
                stem, suffix, n = dest.stem, dest.suffix, 1
                while dest.exists():
                    dest = self._uploads_dir / f"{stem} ({n}){suffix}"
                    n += 1
                size, limit = 0, MAX_UPLOAD_MB * 1024 * 1024
                try:
                    with open(dest, "wb") as f:
                        while chunk := await file.read(1024 * 1024):
                            size += len(chunk)
                            if size > limit:
                                raise ValueError(f"File is over {MAX_UPLOAD_MB} MB")
                            f.write(chunk)
                except Exception as e:
                    dest.unlink(missing_ok=True)
                    return JSONResponse({"error": str(e)}, status_code=400)
                await self.broadcast({"type": "file_received", "name": dest.name, "size": size})
                await self._queue_command(
                    f"[FILE_UPLOADED] path={dest} | name={dest.name} | size={size} bytes | "
                    f"Briefly tell the user the file '{dest.name}' arrived from their phone "
                    f"and ask what they'd like to do with it."
                )
                return JSONResponse({"ok": True, "name": dest.name, "size": size})
        else:
            @app.post("/api/upload")
            async def upload_unavailable():
                return JSONResponse({"error": "Uploads need: pip install python-multipart"},
                                    status_code=501)

        @app.get("/uploads/{name}")
        async def download(name: str, req: Request):
            if not _auth(req):
                return JSONResponse({"error": "Unauthorized"}, status_code=401)
            path = (self._uploads_dir / _safe_filename(name)).resolve()
            if path.parent != self._uploads_dir.resolve() or not path.is_file():
                return JSONResponse({"error": "Not found"}, status_code=404)
            return FileResponse(str(path), filename=path.name)

        @app.websocket("/ws")
        async def ws_ep(websocket: WebSocket, token: str = ""):
            tok = token.strip()
            await websocket.accept()
            if not tok or not any(hmac.compare_digest(tok, valid) for valid in list(self._tokens)):
                # Accept first so the phone sees code 4001 and signs in again.
                await websocket.close(code=4001)
                return
            self._clients.add(websocket)
            for entry in self._history[-50:]:
                try:
                    await websocket.send_json(entry)
                except Exception:
                    break
            try:
                while True:
                    data = await websocket.receive_json()
                    if data.get("type") == "command":
                        enc = data.get("enc", "")
                        t   = self._decrypt(tok, enc) if enc else (data.get("text") or "")
                        await self._queue_command(t or "")
                    elif data.get("type") == "ping":
                        await websocket.send_json({"type": "pong"})
            except (WebSocketDisconnect, RuntimeError):
                pass
            except Exception:
                pass
            finally:
                self._clients.discard(websocket)

        return app

    async def serve(self) -> None:
        if not self._sock:
            print(f"[Dashboard] {self.error}")
            return
        cfg = uvicorn.Config(self.app, log_level="warning", ws="auto")
        server = uvicorn.Server(cfg)
        # Uvicorn's own signal handlers would steal Ctrl+C from AURON.
        server.install_signal_handlers = lambda: None
        print(f"[Dashboard] Phone remote at {self.get_url()}")
        self.running = True
        try:
            await server.serve(sockets=[self._sock])
        except Exception as e:
            self.error = f"Phone remote stopped: {e}"
            print(f"[Dashboard] {self.error}")
        finally:
            self.running = False


def ensure_firewall_rule_async(on_done=None) -> None:
    """Run ensure_firewall_rule() off the UI thread."""
    def _work():
        result = ensure_firewall_rule()
        if on_done:
            try:
                on_done(result)
            except Exception:
                pass
    threading.Thread(target=_work, daemon=True, name="AURON-Firewall").start()
