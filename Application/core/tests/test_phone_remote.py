"""Phone remote: the QR link must open, log in, and carry commands to AURON."""

import asyncio
import base64
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives import padding
    DEPS = True
except Exception:
    DEPS = False


@unittest.skipUnless(DEPS, "fastapi / cryptography not installed")
class PhoneRemoteTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from dashboard import server as srv
        self.srv = srv
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["LOCALAPPDATA"] = self.tmp.name
        srv._devices_file = lambda: Path(self.tmp.name) / "remote_devices.json"
        srv.UPLOADS_DIR = Path(self.tmp.name)
        self.server = srv.DashboardServer()
        self.server._uploads_dir = Path(self.tmp.name)
        self.client = TestClient(self.server.app)

    def tearDown(self):
        if self.server._sock:
            self.server._sock.close()
        self.tmp.cleanup()

    def _login_with_qr(self):
        key = self.server.new_key()
        auto = self.server.get_auto_login_url(key)
        self.assertIn(f"/auto-login?key={key}", auto)
        page = self.client.get("/auto-login", params={"key": key})
        self.assertEqual(page.status_code, 200)
        self.assertIn("fetch('/login'", page.text)
        # Opening the page must not use the key up; only the page's POST does.
        self.assertIn(key, self.server._pending_keys)
        r = self.client.post("/login", json={"pin": key}).json()
        self.assertTrue(r["ok"])
        return key, r

    def test_remote_key_api_used_by_settings_button(self):
        # Settings → OPEN REMOTE CONTROL calls these; get_manual_url was missing.
        self.server.new_key()
        self.assertTrue(self.server.get_url().startswith("http://"))
        self.assertEqual(self.server.get_manual_url(), self.server.get_url())
        self.assertIn(str(self.server.port), self.server.get_url())

    def test_qr_link_logs_in_and_key_is_one_time(self):
        key, r = self._login_with_qr()
        self.assertTrue(r["device_token"])
        again = self.client.post("/login", json={"pin": key})
        self.assertEqual(again.status_code, 401)

    def test_paired_phone_reconnects_after_restart(self):
        _, r = self._login_with_qr()
        if self.server._sock:
            self.server._sock.close()
        restarted = self.srv.DashboardServer()
        try:
            c = TestClient(restarted.app)
            d = c.post("/api/device-login", json={"device_token": r["device_token"]}).json()
            self.assertTrue(d["ok"])
            self.assertTrue(d["token"])
        finally:
            if restarted._sock:
                restarted._sock.close()

    def test_encrypted_command_reaches_queue(self):
        key, r = self._login_with_qr()
        aes = self.srv._derive_key(key)
        iv = os.urandom(16)
        padder = padding.PKCS7(128).padder()
        data = padder.update(b"open notepad") + padder.finalize()
        enc = Cipher(algorithms.AES(aes), modes.CBC(iv)).encryptor()
        blob = base64.b64encode(iv + enc.update(data) + enc.finalize()).decode()
        res = self.client.post("/api/command", json={"enc": blob},
                               headers={"Authorization": f"Bearer {r['token']}"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.server._command_queue.get_nowait(), "open notepad")

    def test_app_page_uses_same_salt_as_server(self):
        html = (Path(self.srv.STATIC_DIR) / "app.html").read_text(encoding="utf-8")
        self.assertIn(self.srv._AES_SALT.decode(), html)

    def test_websocket_connects_and_rejects_bad_token(self):
        _, r = self._login_with_qr()
        with self.client.websocket_connect(f"/ws?token={r['token']}") as ws:
            ws.send_json({"type": "command", "text": "hello"})
            ws.send_json({"type": "ping"})
            self.assertEqual(ws.receive_json()["type"] in ("sys", "pong"), True)
        self.assertEqual(self.server._command_queue.get_nowait(), "hello")
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect) as cm:
            with self.client.websocket_connect("/ws?token=nope") as ws:
                ws.receive_json()
        self.assertEqual(cm.exception.code, 4001)

    def test_unauthorized_command_rejected(self):
        res = self.client.post("/api/command", json={"text": "x"})
        self.assertEqual(res.status_code, 401)

    def test_upload_from_phone(self):
        if not self.srv._UPLOAD_OK:
            self.skipTest("python-multipart not installed")
        _, r = self._login_with_qr()
        hdr = {"Authorization": f"Bearer {r['token']}"}
        res = self.client.post("/api/upload", headers=hdr,
                               files={"file": ("../evil name.txt", b"hi")})
        self.assertEqual(res.status_code, 200)
        name = res.json()["name"]
        self.assertNotIn("/", name)
        dl = self.client.get(f"/uploads/{name}", params={"token": r["token"]})
        self.assertEqual(dl.content, b"hi")

    def test_lan_ip_prefers_home_wifi(self):
        self.assertTrue(self.srv._is_lan("192.168.1.5"))
        self.assertFalse(self.srv._is_lan("127.0.0.1"))
        self.assertLess(self.srv._lan_rank("192.168.1.5"), self.srv._lan_rank("172.22.0.1"))


if __name__ == "__main__":
    unittest.main()
