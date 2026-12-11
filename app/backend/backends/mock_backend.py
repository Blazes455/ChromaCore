import threading
from typing import Any, Dict, List, Optional, Tuple

from app.backend.backends.base import RGBBackend, RGBDevice


class MockBackend(RGBBackend):
    """Simulated multi-vendor RGB backend for local verification and UI testing (--mock)."""

    name = "mock"

    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        self._lock = threading.RLock()
        self._cfg: Dict[str, Any] = dict(cfg or {})
        self._connected: bool = False
        self._devices: List[RGBDevice] = self._build_mock_devices()
        self.last_colors: Dict[str, Tuple[int, int, int]] = {}
        self.last_modes: Dict[str, str] = {}
        self.apply_counts: Dict[str, int] = {}
        self.shutdown_called: bool = False

    def _build_mock_devices(self) -> List[RGBDevice]:
        return [
            RGBDevice(
                id="openrgb_asus_prime_z490_a_0",
                name="ASUS PRIME Z490-A",
                vendor="ASUS",
                device_type="Motherboard",
                backend="openrgb",
                led_count=128,
                zones=["Onboard", "ARGB Header 1", "ARGB Header 2"],
                available_modes=["Direct", "Static", "Breathing", "Rainbow"],
                default_split_group="A",
                connected=True,
            ),
            RGBDevice(
                id="openrgb_corsair_commander_core_0",
                name="Corsair H150i / Commander Core",
                vendor="Corsair",
                device_type="Cooler",
                backend="openrgb",
                led_count=125,
                zones=["Pump Head", "Fan 1", "Fan 2", "Fan 3", "Fan 4", "Fan 5", "Fan 6"],
                available_modes=["Direct", "Static", "Breathing"],
                default_split_group="B",
                connected=True,
            ),
            RGBDevice(
                id="openrgb_gskill_trident_z_0",
                name="G.Skill Trident Z RGB",
                vendor="G.Skill",
                device_type="DRAM",
                backend="openrgb",
                led_count=16,
                zones=["DIMM A2", "DIMM B2"],
                available_modes=["Direct", "Static", "Rainbow"],
                default_split_group="A",
                connected=True,
            ),
            RGBDevice(
                id="steelseries_keyboard",
                name="SteelSeries Apex Pro TKL",
                vendor="SteelSeries",
                device_type="Keyboard",
                backend="steelseries",
                led_count=92,
                zones=["Per-Key Matrix"],
                available_modes=["GameSense"],
                default_split_group="B",
                connected=True,
            ),
            RGBDevice(
                id="steelseries_mouse",
                name="SteelSeries Aerox 3 Wireless",
                vendor="SteelSeries",
                device_type="Mouse",
                backend="steelseries",
                led_count=3,
                zones=["3-Zone Underglow"],
                available_modes=["GameSense"],
                default_split_group="B",
                connected=True,
            ),
        ]

    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    def connect(self) -> bool:
        with self._lock:
            self._connected = True
            return True

    def rescan(self) -> List[RGBDevice]:
        with self._lock:
            self._connected = True
            return list(self._devices)

    def get_devices(self) -> List[RGBDevice]:
        with self._lock:
            if not self._connected:
                return []
            return list(self._devices)

    def apply_device_color(
        self,
        device_id: str,
        rgb: Tuple[int, int, int],
        openrgb_mode: str = "auto",
    ) -> bool:
        with self._lock:
            if not self._connected:
                return False
            if not any(d.id == device_id for d in self._devices):
                return False
            self.last_colors[device_id] = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
            self.last_modes[device_id] = openrgb_mode or "auto"
            self.apply_counts[device_id] = self.apply_counts.get(device_id, 0) + 1
            return True

    def shutdown(self) -> None:
        with self._lock:
            # Preserve last_colors on shutdown to guarantee LEDs stay as-is on exit.
            self.shutdown_called = True
            self._connected = False
