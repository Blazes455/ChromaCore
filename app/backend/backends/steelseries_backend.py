import json
import queue
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from app.backend.backends.base import RGBBackend, RGBDevice
from app.backend.paths import find_steelseries_core_props

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    requests = None
    REQUESTS_AVAILABLE = False

DEFAULT_KEYS: List[int] = list(range(4, 115)) + list(range(224, 232))


class SteelSeriesBackend(RGBBackend):
    name = "steelseries"
    GAME_ID = "CHROMA_CORE"
    KB_EVENT = "LIGHTING_KEYBOARD"
    MOUSE_EVENT = "LIGHTING_MOUSE"

    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self._lock = threading.RLock()
        self._cfg: Dict[str, Any] = dict(cfg or {})
        self._address: Optional[str] = None
        self._connected: bool = False
        self._bound_events: set[str] = set()
        self._session = requests.Session() if REQUESTS_AVAILABLE else None
        self._ticks: Dict[str, int] = {self.KB_EVENT: 0, self.MOUSE_EVENT: 0}
        self._queues: Dict[str, queue.Queue] = {
            "steelseries_keyboard": queue.Queue(maxsize=2),
            "steelseries_mouse": queue.Queue(maxsize=2),
        }
        self._stop_event = threading.Event()
        self._worker_threads: List[threading.Thread] = []
        self._last_reconnect_attempt: float = 0.0
        self._start_workers()

    def _start_workers(self) -> None:
        self._stop_event.clear()
        for dev_id, event_name in (
            ("steelseries_keyboard", self.KB_EVENT),
            ("steelseries_mouse", self.MOUSE_EVENT),
        ):
            t = threading.Thread(
                target=self._dispatch_worker,
                args=(dev_id, event_name),
                daemon=True,
                name=f"ss-dispatch-{dev_id}",
            )
            t.start()
            self._worker_threads.append(t)

        hb = threading.Thread(
            target=self._heartbeat_worker,
            daemon=True,
            name="ss-heartbeat",
        )
        hb.start()
        self._worker_threads.append(hb)

    def update_config(self, cfg: Dict[str, Any]) -> None:
        with self._lock:
            old_addr = self._cfg.get("address")
            old_props = self._cfg.get("core_props_path")
            old_keys = self._cfg.get("keyboard_zone_keys")
            old_enabled = self._cfg.get("enabled", True)
            self._cfg = dict(cfg or {})
            if (
                old_addr != self._cfg.get("address")
                or old_props != self._cfg.get("core_props_path")
                or old_keys != self._cfg.get("keyboard_zone_keys")
                or old_enabled != self._cfg.get("enabled", True)
            ):
                self._connected = False
                self._bound_events.clear()

    def _post_json(self, path: str, payload: Dict[str, Any], timeout: float = 0.6) -> bool:
        addr = self._address
        if not addr:
            return False
        url = f"http://{addr}{path}"
        if self._session is not None:
            resp = self._session.post(url, json=payload, timeout=timeout)
            return 200 <= resp.status_code < 300

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= getattr(resp, "status", 200) < 300

    def _resolve_address(self) -> Optional[str]:
        explicit = str(self._cfg.get("address") or "").strip()
        if explicit:
            explicit = explicit.removeprefix("http://").removeprefix("https://").rstrip("/")
            return explicit or None

        props_path = find_steelseries_core_props(str(self._cfg.get("core_props_path") or ""))
        if not props_path:
            return None
        try:
            with open(props_path, "r", encoding="utf-8") as f:
                props = json.load(f)
            addr = str(props.get("address") or "").strip()
            return addr or None
        except Exception:
            return None

    def is_connected(self) -> bool:
        with self._lock:
            return self._connected and bool(self._address)

    def connect(self) -> bool:
        with self._lock:
            if not self._cfg.get("enabled", True):
                self._connected = False
                self._address = None
                self._bound_events.clear()
                return False

            addr = self._resolve_address()
            if not addr:
                self._connected = False
                self._address = None
                return False

            self._address = addr
            try:
                ok = self._post_json(
                    "/game_metadata",
                    {
                        "game": self.GAME_ID,
                        "game_display_name": "ChromaCore RGB",
                        "icon_color_id": 5,
                    },
                    timeout=1.0,
                )
                if ok:
                    self._connected = True
                    self._bound_events.clear()
                    print(f"[SteelSeriesBackend] Connected to GameSense at {addr}")
                    return True
            except Exception:
                pass

            self._connected = False
            return False

    def rescan(self) -> List[RGBDevice]:
        if not self.is_connected():
            self.connect()
        return self.get_devices()

    def get_devices(self) -> List[RGBDevice]:
        with self._lock:
            if not self._cfg.get("enabled", True) or not self._connected:
                return []

            devices: List[RGBDevice] = []
            if self._cfg.get("keyboard_enabled", True):
                keys = self._cfg.get("keyboard_zone_keys") or DEFAULT_KEYS
                devices.append(
                    RGBDevice(
                        id="steelseries_keyboard",
                        name="SteelSeries Keyboard",
                        vendor="SteelSeries",
                        device_type="Keyboard",
                        backend="steelseries",
                        led_count=len(keys),
                        zones=["Per-Key Zones"],
                        available_modes=["GameSense"],
                        default_split_group="B",
                        connected=True,
                    )
                )
            if self._cfg.get("mouse_enabled", True):
                devices.append(
                    RGBDevice(
                        id="steelseries_mouse",
                        name="SteelSeries Mouse",
                        vendor="SteelSeries",
                        device_type="Mouse",
                        backend="steelseries",
                        led_count=3,
                        zones=["All Mouse Zones"],
                        available_modes=["GameSense"],
                        default_split_group="B",
                        connected=True,
                    )
                )
            return devices

    def _bind_event(self, event_name: str) -> None:
        if event_name in self._bound_events:
            return
        ctx = {"mode": "context-color", "context-frame-key": "zone-color"}
        if event_name == self.KB_EVENT:
            keys = self._cfg.get("keyboard_zone_keys") or DEFAULT_KEYS
            handlers = [{"device-type": "rgb-per-key-zones", "custom-zone-keys": list(keys), **ctx}]
        else:
            handlers = [{"device-type": "mouse", "zone": "all", **ctx}]

        self._post_json(
            "/bind_game_event",
            {
                "game": self.GAME_ID,
                "event": event_name,
                "min_value": 0,
                "max_value": 100,
                "handlers": handlers,
            },
            timeout=0.6,
        )
        self._bound_events.add(event_name)

    def _dispatch_worker(self, dev_id: str, event_name: str) -> None:
        q = self._queues[dev_id]
        while not self._stop_event.is_set():
            try:
                rgb = q.get(timeout=0.5)
            except queue.Empty:
                continue

            if not self.is_connected():
                continue

            try:
                with self._lock:
                    self._bind_event(event_name)
                    self._ticks[event_name] = (self._ticks[event_name] + 1) % 2
                    tick = self._ticks[event_name]

                self._post_json(
                    "/game_event",
                    {
                        "game": self.GAME_ID,
                        "event": event_name,
                        "data": {
                            "value": 50 + tick,
                            "frame": {
                                "zone-color": {
                                    "red": int(rgb[0]),
                                    "green": int(rgb[1]),
                                    "blue": int(rgb[2]),
                                }
                            },
                        },
                    },
                    timeout=0.4,
                )
            except Exception:
                with self._lock:
                    self._connected = False
                    self._bound_events.clear()

    def _heartbeat_worker(self) -> None:
        while not self._stop_event.is_set():
            interval = max(1.0, float(self._cfg.get("heartbeat_interval_sec") or 10.0))
            if self._stop_event.wait(interval):
                break
            if not self._cfg.get("enabled", True):
                continue
            if not self.is_connected():
                self.connect()
                continue
            try:
                self._post_json("/game_heartbeat", {"game": self.GAME_ID}, timeout=0.6)
            except Exception:
                with self._lock:
                    self._connected = False
                    self._bound_events.clear()

    def apply_device_color(
        self,
        device_id: str,
        rgb: Tuple[int, int, int],
        openrgb_mode: str = "auto",
    ) -> bool:
        if device_id not in self._queues:
            return False

        with self._lock:
            if not self._cfg.get("enabled", True):
                return False
            if device_id == "steelseries_keyboard" and not self._cfg.get("keyboard_enabled", True):
                return False
            if device_id == "steelseries_mouse" and not self._cfg.get("mouse_enabled", True):
                return False

            if not self.is_connected():
                now = time.monotonic()
                if now - self._last_reconnect_attempt >= 5.0:
                    self._last_reconnect_attempt = now
                    self.connect()
                if not self.is_connected():
                    return False

        q = self._queues[device_id]
        if q.full():
            try:
                q.get_nowait()
            except queue.Empty:
                pass
        try:
            q.put_nowait((int(rgb[0]), int(rgb[1]), int(rgb[2])))
            return True
        except Exception:
            return False

    def shutdown(self) -> None:
        # Stop threads cleanly without resetting or removing active SteelSeries colors.
        self._stop_event.set()
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
