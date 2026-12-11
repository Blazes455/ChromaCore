import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from wsproto import WSConnection
from wsproto.connection import ConnectionType
from wsproto.events import AcceptConnection, CloseConnection, Message, Request, TextMessage


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestAPIAndWebSocket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.port = _find_free_port()
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.proc = subprocess.Popen(
            [
                sys.executable,
                "run_app.py",
                "--mock",
                "--no-tray",
                "--no-browser",
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.port),
                "--data-dir",
                cls.tmpdir.name,
            ],
            cwd="/home/antigravity/chromacore",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        deadline = time.time() + 12.0
        ready = False
        while time.time() < deadline:
            if cls.proc.poll() is not None:
                out, err = cls.proc.communicate()
                raise RuntimeError(f"Server exited early: {out.decode()} {err.decode()}")
            try:
                with urllib.request.urlopen(f"{cls.base_url}/api/status", timeout=1.0) as r:
                    if r.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.2)
        if not ready:
            cls.proc.kill()
            raise RuntimeError("Timed out waiting for ChromaCore test server.")

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        cls.tmpdir.cleanup()

    def _req(self, method: str, path: str, body=None):
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            if "application/json" in ctype:
                return resp.status, json.loads(raw)
            return resp.status, raw

    def test_dashboard_and_status_endpoints(self):
        code, html = self._req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn("ChromaCore", html)

        code, status = self._req("GET", "/api/status")
        self.assertEqual(code, 200)
        self.assertTrue(status["override_sources"]["mock_mode"])
        self.assertEqual(len(status["presets"]), 24)
        self.assertGreaterEqual(len(status["devices"]), 5)

        code, sensors = self._req("GET", "/api/sensors")
        self.assertEqual(code, 200)
        self.assertIn("gpu", sensors)
        self.assertIn("cpu", sensors)

    def test_devices_and_overrides_endpoints(self):
        code, devs = self._req("GET", "/api/devices")
        self.assertEqual(code, 200)
        target_id = devs["devices"][0]["id"]

        code, res = self._req(
            "PUT",
            f"/api/devices/{target_id}/override",
            {"alias": "Main Mobo", "channel_order": "GRB", "brightness_scale": 75},
        )
        self.assertEqual(code, 200)
        self.assertEqual(res["device"]["display_name"], "Main Mobo")
        self.assertEqual(res["device"]["override"]["channel_order"], "GRB")

        code, res = self._req("DELETE", f"/api/devices/{target_id}/override")
        self.assertEqual(code, 200)
        self.assertEqual(res["device"]["override"]["channel_order"], "RGB")

        code, rescan = self._req("POST", "/api/devices/rescan", {})
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(rescan["devices"]), 5)

    def test_rgb_presets_audio_and_config_bundle_endpoints(self):
        code, _ = self._req("POST", "/api/rgb/color", {"r": 12, "g": 200, "b": 255})
        self.assertEqual(code, 200)

        code, _ = self._req("POST", "/api/rgb/settings", {"mode": "audio", "brightness": 85})
        self.assertEqual(code, 200)

        code, audio_res = self._req("GET", "/api/audio/devices")
        self.assertEqual(code, 200)
        self.assertGreaterEqual(len(audio_res["devices"]), 2)

        code, _ = self._req("POST", "/api/audio/device", {"device_id": "mock_sonar"})
        self.assertEqual(code, 200)

        # Custom preset CRUD
        code, created = self._req(
            "POST",
            "/api/presets/custom",
            {"name": "API Test Preset", "snapshot_current": True, "include_device_overrides": True},
        )
        self.assertEqual(code, 200)
        pid = created["preset"]["id"]

        code, updated = self._req("PUT", f"/api/presets/custom/{pid}", {"name": "API Test Updated"})
        self.assertEqual(code, 200)
        self.assertEqual(updated["preset"]["name"], "API Test Updated")

        code, applied = self._req("POST", "/api/presets/apply", {"preset_id": "infinite_void"})
        self.assertEqual(code, 200)
        self.assertEqual(applied["rgb"]["active_preset_id"], "infinite_void")

        code, _ = self._req("DELETE", f"/api/presets/custom/{pid}")
        self.assertEqual(code, 200)

        # Config update, sanitized bundle export, import, reset
        code, cfg_put = self._req(
            "PUT",
            "/api/config",
            {
                "backends": {"openrgb": {"exe_path": r"C:\Local\OpenRGB.exe"}},
                "ui": {"emblem": "prism", "app_title": "FriendRig"},
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(cfg_put["config"]["ui"]["emblem"], "prism")

        code, bundle = self._req("GET", "/api/config/export?sanitize=true&bundle=true")
        self.assertEqual(code, 200)
        self.assertEqual(bundle["config"]["backends"]["openrgb"]["exe_path"], "")
        self.assertEqual(bundle["config"]["ui"]["app_title"], "FriendRig")

        bundle["config"]["ui"]["app_title"] = "ImportedFriend"
        code, imp = self._req("POST", "/api/config/import", bundle)
        self.assertEqual(code, 200)
        self.assertEqual(imp["config"]["ui"]["app_title"], "ImportedFriend")

        code, rst = self._req("POST", "/api/config/reset", {})
        self.assertEqual(code, 200)
        self.assertEqual(rst["config"]["ui"]["emblem"], "blood_angels")

    def test_websocket_streaming_and_command(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=4.0)
        try:
            ws = WSConnection(ConnectionType.CLIENT)
            sock.sendall(ws.send(Request(host=f"127.0.0.1:{self.port}", target="/ws")))

            handshake_ok = False
            first_msg = None
            text_acc = ""
            deadline = time.time() + 4.0
            while time.time() < deadline and first_msg is None:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                ws.receive_data(chunk)
                for event in ws.events():
                    if isinstance(event, AcceptConnection):
                        handshake_ok = True
                    elif isinstance(event, TextMessage):
                        text_acc += event.data
                        if event.message_finished:
                            first_msg = json.loads(text_acc)
                            text_acc = ""

            self.assertTrue(handshake_ok)
            self.assertIsNotNone(first_msg)
            self.assertEqual(first_msg["type"], "telemetry")

            # Send apply_preset command over WS
            cmd = json.dumps({"action": "apply_preset", "preset_id": "sanguinary_guard"})
            sock.sendall(ws.send(Message(data=cmd)))

            updated_msg = None
            deadline = time.time() + 4.0
            text_acc = ""
            while time.time() < deadline and updated_msg is None:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                ws.receive_data(chunk)
                for event in ws.events():
                    if isinstance(event, TextMessage):
                        text_acc += event.data
                        if event.message_finished:
                            parsed = json.loads(text_acc)
                            text_acc = ""
                            if parsed.get("rgb", {}).get("active_preset_id") == "sanguinary_guard":
                                updated_msg = parsed

            self.assertIsNotNone(updated_msg)
            sock.sendall(ws.send(CloseConnection(code=1000)))
        finally:
            sock.close()


if __name__ == "__main__":
    unittest.main()
