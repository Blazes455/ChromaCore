import re
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from app.backend.backends.base import RGBBackend, RGBDevice
from app.backend.paths import find_openrgb_exe

try:
    from openrgb import OpenRGBClient
    from openrgb.utils import RGBColor
    OPENRGB_AVAILABLE = True
except ImportError:
    OpenRGBClient = None
    RGBColor = None
    OPENRGB_AVAILABLE = False


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "device").lower()).strip("_")
    return slug or "device"


def _infer_vendor(name: str, dev_obj: Any) -> str:
    vendor_attr = ""
    try:
        md = getattr(dev_obj, "metadata", None)
        if md and getattr(md, "vendor", None):
            vendor_attr = str(md.vendor).strip()
    except Exception:
        pass
    if vendor_attr:
        return vendor_attr

    low = (name or "").lower()
    for token, label in (
        ("asus", "ASUS"),
        ("rog", "ASUS"),
        ("prime", "ASUS"),
        ("corsair", "Corsair"),
        ("msi", "MSI"),
        ("gigabyte", "Gigabyte"),
        ("aorus", "Gigabyte"),
        ("asrock", "ASRock"),
        ("g.skill", "G.Skill"),
        ("trident", "G.Skill"),
        ("kingston", "Kingston"),
        ("hyperx", "HyperX"),
        ("crucial", "Crucial"),
        ("razer", "Razer"),
        ("logitech", "Logitech"),
        ("steelseries", "SteelSeries"),
        ("nzxt", "NZXT"),
        ("lian li", "Lian Li"),
        ("cooler master", "Cooler Master"),
        ("evga", "EVGA"),
        ("sapphire", "Sapphire"),
        ("amd", "AMD"),
        ("nvidia", "NVIDIA"),
    ):
        if token in low:
            return label
    return "OpenRGB"


def _infer_split_group(device_type: str) -> str:
    low = (device_type or "").lower()
    if any(k in low for k in ("motherboard", "gpu", "dram", "ram", "memory", "ledstrip", "strip")):
        return "A"
    return "B"


class OpenRGBBackend(RGBBackend):
    name = "openrgb"

    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self._lock = threading.RLock()
        self._cfg: Dict[str, Any] = dict(cfg or {})
        self._client: Any = None
        self._connected: bool = False
        self._devices: List[RGBDevice] = []
        self._dev_map: Dict[str, Any] = {}
        self._applied_modes: Dict[str, str] = {}
        self._last_reconnect_attempt: float = 0.0

    def update_config(self, cfg: Dict[str, Any]) -> None:
        with self._lock:
            old_host = self._cfg.get("host")
            old_port = self._cfg.get("port")
            old_enabled = self._cfg.get("enabled", True)
            self._cfg = dict(cfg or {})
            if (
                old_host != self._cfg.get("host")
                or old_port != self._cfg.get("port")
                or old_enabled != self._cfg.get("enabled", True)
            ):
                self._disconnect_client_locked()

    def _disconnect_client_locked(self) -> None:
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
        self._client = None
        self._connected = False
        self._devices = []
        self._dev_map = {}
        self._applied_modes = {}

    def is_connected(self) -> bool:
        with self._lock:
            return self._connected and self._client is not None

    def connect(self) -> bool:
        with self._lock:
            if not self._cfg.get("enabled", True):
                self._disconnect_client_locked()
                return False

            if not OPENRGB_AVAILABLE:
                self._connected = False
                return False

            host = str(self._cfg.get("host") or "127.0.0.1")
            port = int(self._cfg.get("port") or 6742)

            if self._try_connect_locked(host, port):
                return True

            if self._cfg.get("auto_launch", True):
                exe = find_openrgb_exe(str(self._cfg.get("exe_path") or ""))
                if exe:
                    try:
                        subprocess.Popen(
                            [exe, "--server", "--startminimized"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        for _ in range(8):
                            time.sleep(1.0)
                            if self._try_connect_locked(host, port):
                                return True
                    except Exception as exc:
                        print(f"[OpenRGBBackend] Failed to launch {exe}: {exc}")

            self._connected = False
            return False

    def _try_connect_locked(self, host: str, port: int) -> bool:
        try:
            client = OpenRGBClient(address=host, port=port, name="ChromaCore")
            self._client = client
            self._connected = True
            self._refresh_device_catalog_locked()
            print(f"[OpenRGBBackend] Connected to {host}:{port} ({len(self._devices)} devices)")
            return True
        except Exception:
            self._client = None
            self._connected = False
            return False

    def _refresh_device_catalog_locked(self) -> None:
        if not self._client:
            self._devices = []
            self._dev_map = {}
            return

        counts: Dict[str, int] = {}
        devices: List[RGBDevice] = []
        dev_map: Dict[str, Any] = {}

        for raw_dev in self._client.devices:
            dev_name = str(getattr(raw_dev, "name", "OpenRGB Device") or "OpenRGB Device")
            slug = _slugify(dev_name)
            idx = counts.get(slug, 0)
            counts[slug] = idx + 1
            dev_id = f"openrgb_{slug}_{idx}"

            dtype_obj = getattr(raw_dev, "type", "Unknown")
            dtype_str = str(getattr(dtype_obj, "name", dtype_obj) or "Unknown")

            zones = []
            led_count = 0
            try:
                for z in getattr(raw_dev, "zones", []) or []:
                    zones.append(str(getattr(z, "name", "Zone")))
                    led_count += len(getattr(z, "leds", []) or [])
            except Exception:
                pass
            if led_count == 0:
                try:
                    led_count = len(getattr(raw_dev, "leds", []) or [])
                except Exception:
                    led_count = 0

            modes = []
            try:
                for m in getattr(raw_dev, "modes", []) or []:
                    mname = str(getattr(m, "name", m) or "").strip()
                    if mname:
                        modes.append(mname)
            except Exception:
                pass
            if not modes:
                modes = ["Direct", "Static"]

            device = RGBDevice(
                id=dev_id,
                name=dev_name,
                vendor=_infer_vendor(dev_name, raw_dev),
                device_type=dtype_str,
                backend="openrgb",
                led_count=led_count,
                zones=zones or ["Default Zone"],
                available_modes=modes,
                default_split_group=_infer_split_group(dtype_str),
                connected=True,
            )
            devices.append(device)
            dev_map[dev_id] = raw_dev

        # Balance split groups if all devices fell on one side
        groups = {d.default_split_group for d in devices}
        if len(devices) >= 2 and len(groups) == 1:
            for idx, dev in enumerate(devices):
                dev.default_split_group = "A" if idx % 2 == 0 else "B"

        self._devices = devices
        self._dev_map = dev_map

    def rescan(self) -> List[RGBDevice]:
        with self._lock:
            if not self._cfg.get("enabled", True):
                return []
            if not self.is_connected():
                self.connect()
                return list(self._devices)
            try:
                self._client.update()
                self._refresh_device_catalog_locked()
            except Exception:
                self._disconnect_client_locked()
            return list(self._devices)

    def get_devices(self) -> List[RGBDevice]:
        with self._lock:
            return list(self._devices)

    def _ensure_mode_locked(self, device_id: str, raw_dev: Any, requested_mode: str) -> None:
        effective = (requested_mode or "auto").strip()
        if effective.lower() == "auto":
            effective = str(self._cfg.get("default_mode") or "auto").strip()
        if self._applied_modes.get(device_id) == effective:
            return

        candidates = ["Direct", "Static", "Custom"] if effective.lower() == "auto" else [effective]
        for cand in candidates:
            try:
                raw_dev.set_mode(cand)
                self._applied_modes[device_id] = effective
                return
            except Exception:
                continue
        self._applied_modes[device_id] = effective

    def apply_device_color(
        self,
        device_id: str,
        rgb: Tuple[int, int, int],
        openrgb_mode: str = "auto",
    ) -> bool:
        with self._lock:
            if not self._cfg.get("enabled", True) or not OPENRGB_AVAILABLE:
                return False

            if not self.is_connected():
                now = time.monotonic()
                interval = float(self._cfg.get("reconnect_interval_sec") or 5.0)
                if now - self._last_reconnect_attempt >= interval:
                    self._last_reconnect_attempt = now
                    host = str(self._cfg.get("host") or "127.0.0.1")
                    port = int(self._cfg.get("port") or 6742)
                    self._try_connect_locked(host, port)
                if not self.is_connected():
                    return False

            raw_dev = self._dev_map.get(device_id)
            if raw_dev is None:
                return False

            try:
                self._ensure_mode_locked(device_id, raw_dev, openrgb_mode)
                raw_dev.set_color(RGBColor(rgb[0], rgb[1], rgb[2]), fast=True)
                return True
            except Exception:
                self._disconnect_client_locked()
                return False

    def shutdown(self) -> None:
        with self._lock:
            # Closing client leaves hardware LEDs untouched in their current state.
            self._disconnect_client_locked()
