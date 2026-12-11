import copy
import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

from app.backend.backends.base import CHANNEL_ORDERS
from app.backend.paths import get_user_data_dir

VALID_MODES = ("static", "breathing", "rainbow", "thermal", "split", "audio", "off")
VALID_SENSOR_SOURCES = ("auto", "gpu_core", "gpu_hotspot", "cpu_package")
VALID_PALETTE_MODES = ("single", "dual")

DEFAULT_STATE: Dict[str, Any] = {
    "power": True,
    "sync_all": True,
    "mode": "static",
    "color": {"r": 255, "g": 0, "b": 0},
    "secondary_color": {"r": 123, "g": 44, "b": 191},
    "brightness": 100,
    "speed": 50,
    "active_preset_id": "red_thirst",
    "thermal": {
        "sensor_source": "auto",
        "low_temp": 40.0,
        "mid_temp": 65.0,
        "high_temp": 80.0,
    },
    "audio": {
        "sensitivity": 1.2,
        "smoothing": 0.35,
        "silence_threshold": 0.04,
        "idle_brightness": 25,
        "palette_mode": "single",
    },
    "device_overrides": {},
}


def clamp_rgb(color: Any, fallback: Optional[Dict[str, int]] = None) -> Dict[str, int]:
    fb = fallback or {"r": 255, "g": 0, "b": 0}
    if not isinstance(color, dict):
        return dict(fb)
    out = {}
    for ch in ("r", "g", "b"):
        try:
            out[ch] = max(0, min(255, int(color.get(ch, fb[ch]))))
        except (TypeError, ValueError):
            out[ch] = fb[ch]
    return out


def normalize_device_override(raw: Optional[Dict[str, Any]], default_split_group: str = "A") -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    mode = str(raw.get("mode") or "static").lower()
    if mode == "domain_clash":
        mode = "split"
    if mode not in VALID_MODES:
        mode = "static"

    order = str(raw.get("channel_order") or "RGB").upper()
    if order not in CHANNEL_ORDERS:
        order = "RGB"

    split_group = str(raw.get("split_group") or default_split_group).upper()
    if split_group not in ("A", "B"):
        split_group = default_split_group if default_split_group in ("A", "B") else "A"

    try:
        brightness = max(0, min(100, int(raw.get("brightness", 100))))
    except (TypeError, ValueError):
        brightness = 100

    try:
        brightness_scale = max(0, min(100, int(raw.get("brightness_scale", 100))))
    except (TypeError, ValueError):
        brightness_scale = 100

    try:
        speed = max(1, min(100, int(raw.get("speed", 50))))
    except (TypeError, ValueError):
        speed = 50

    return {
        "enabled": bool(raw.get("enabled", True)),
        "alias": str(raw.get("alias") or "").strip(),
        "follow_master": bool(raw.get("follow_master", True)),
        "mode": mode,
        "color": clamp_rgb(raw.get("color"), {"r": 255, "g": 0, "b": 0}),
        "secondary_color": clamp_rgb(raw.get("secondary_color"), {"r": 123, "g": 44, "b": 191}),
        "brightness": brightness,
        "brightness_scale": brightness_scale,
        "speed": speed,
        "channel_order": order,
        "split_group": split_group,
        "openrgb_mode": str(raw.get("openrgb_mode") or "auto").strip() or "auto",
    }


def validate_state(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    state = copy.deepcopy(DEFAULT_STATE)

    if "power" in raw:
        state["power"] = bool(raw["power"])
    if "sync_all" in raw:
        state["sync_all"] = bool(raw["sync_all"])

    mode = str(raw.get("mode", state["mode"])).lower()
    if mode == "domain_clash":
        mode = "split"
    state["mode"] = mode if mode in VALID_MODES else "static"

    if "color" in raw:
        state["color"] = clamp_rgb(raw["color"], state["color"])
    if "secondary_color" in raw:
        state["secondary_color"] = clamp_rgb(raw["secondary_color"], state["secondary_color"])

    try:
        state["brightness"] = max(0, min(100, int(raw.get("brightness", state["brightness"]))))
    except (TypeError, ValueError):
        pass

    try:
        state["speed"] = max(1, min(100, int(raw.get("speed", state["speed"]))))
    except (TypeError, ValueError):
        pass

    if "active_preset_id" in raw:
        val = raw.get("active_preset_id")
        state["active_preset_id"] = str(val).strip() if val else None

    if isinstance(raw.get("thermal"), dict):
        t = raw["thermal"]
        src = str(t.get("sensor_source", "auto")).lower()
        state["thermal"]["sensor_source"] = src if src in VALID_SENSOR_SOURCES else "auto"
        try:
            low = float(t.get("low_temp", state["thermal"]["low_temp"]))
            mid = float(t.get("mid_temp", state["thermal"]["mid_temp"]))
            high = float(t.get("high_temp", state["thermal"]["high_temp"]))
            low = max(10.0, min(90.0, low))
            mid = max(low + 1.0, min(100.0, mid))
            high = max(mid + 1.0, min(115.0, high))
            state["thermal"]["low_temp"] = low
            state["thermal"]["mid_temp"] = mid
            state["thermal"]["high_temp"] = high
        except (TypeError, ValueError):
            pass

    if isinstance(raw.get("audio"), dict):
        a = raw["audio"]
        try:
            state["audio"]["sensitivity"] = max(0.2, min(4.0, float(a.get("sensitivity", 1.2))))
        except (TypeError, ValueError):
            pass
        try:
            state["audio"]["smoothing"] = max(0.0, min(0.95, float(a.get("smoothing", 0.35))))
        except (TypeError, ValueError):
            pass
        try:
            state["audio"]["silence_threshold"] = max(0.0, min(0.5, float(a.get("silence_threshold", 0.04))))
        except (TypeError, ValueError):
            pass
        try:
            state["audio"]["idle_brightness"] = max(0, min(100, int(a.get("idle_brightness", 25))))
        except (TypeError, ValueError):
            pass
        pm = str(a.get("palette_mode", "single")).lower()
        state["audio"]["palette_mode"] = pm if pm in VALID_PALETTE_MODES else "single"

    overrides = raw.get("device_overrides")
    if isinstance(overrides, dict):
        cleaned = {}
        for dev_id, ov in overrides.items():
            if isinstance(dev_id, str) and dev_id.strip():
                cleaned[dev_id.strip()] = normalize_device_override(ov)
        state["device_overrides"] = cleaned

    return state


def atomic_write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


class StateStore:
    """Thread-safe atomic JSON store for live RGB state and custom user presets."""

    def __init__(self, data_dir: Optional[str] = None, debounce_sec: float = 0.25):
        self._lock = threading.RLock()
        self.data_dir = get_user_data_dir(data_dir)
        self.state_path = os.path.join(self.data_dir, "state.json")
        self.custom_presets_path = os.path.join(self.data_dir, "custom_presets.json")
        self._debounce_sec = debounce_sec
        self._timer: Optional[threading.Timer] = None
        self._state: Dict[str, Any] = self._load_state()
        self._custom_presets: List[Dict[str, Any]] = self._load_custom_presets()

    def _load_state(self) -> Dict[str, Any]:
        if os.path.isfile(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                return validate_state(raw)
            except Exception as exc:
                print(f"[StateStore] Warning reading {self.state_path}: {exc}")
        return copy.deepcopy(DEFAULT_STATE)

    def _load_custom_presets(self) -> List[Dict[str, Any]]:
        if os.path.isfile(self.custom_presets_path):
            try:
                with open(self.custom_presets_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    return [p for p in raw if isinstance(p, dict) and p.get("id")]
            except Exception as exc:
                print(f"[StateStore] Warning reading {self.custom_presets_path}: {exc}")
        return []

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._state)

    def save_state(self, state: Dict[str, Any], immediate: bool = False) -> Dict[str, Any]:
        with self._lock:
            self._state = validate_state(state)
            if immediate:
                if self._timer is not None:
                    self._timer.cancel()
                    self._timer = None
                atomic_write_json(self.state_path, self._state)
            else:
                self._schedule_state_save_locked()
            return copy.deepcopy(self._state)

    def _schedule_state_save_locked(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(self._debounce_sec, self.flush)
        self._timer.daemon = True
        self._timer.start()

    def flush(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            atomic_write_json(self.state_path, self._state)

    def get_custom_presets(self) -> List[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._custom_presets)

    def save_custom_presets(self, presets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock:
            self._custom_presets = copy.deepcopy(presets)
            atomic_write_json(self.custom_presets_path, self._custom_presets)
            return copy.deepcopy(self._custom_presets)
