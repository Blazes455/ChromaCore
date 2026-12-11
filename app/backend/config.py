import copy
import json
import os
import threading
from typing import Any, Dict, List, Optional

from app.backend.paths import get_user_data_dir

DEFAULT_KEYBOARD_ZONE_KEYS: List[int] = list(range(4, 115)) + list(range(224, 232))

ALLOWED_BROWSER_MODES = ("auto", "edge", "chrome", "brave", "default", "none")
ALLOWED_EMBLEMS = ("blood_angels", "prism", "none")

DEFAULT_CONFIG: Dict[str, Any] = {
    "server": {
        "host": "127.0.0.1",
        "port": 7860,
    },
    "launcher": {
        "browser_mode": "auto",
        "browser_path": "",
        "tray_enabled": True,
    },
    "backends": {
        "openrgb": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": 6742,
            "auto_launch": True,
            "exe_path": "",
            "default_mode": "auto",
            "reconnect_interval_sec": 5.0,
        },
        "steelseries": {
            "enabled": True,
            "core_props_path": "",
            "address": "",
            "keyboard_enabled": True,
            "mouse_enabled": True,
            "heartbeat_interval_sec": 10.0,
            "keyboard_zone_keys": list(DEFAULT_KEYBOARD_ZONE_KEYS),
        },
    },
    "telemetry": {
        "enabled": True,
        "lhm_dll_path": "",
        "poll_interval_ms": 500,
        "hardware_labels": {
            "cpu_name": "",
            "gpu_name": "",
            "motherboard_name": "",
            "cooler_name": "",
        },
    },
    "audio": {
        "enabled": True,
        "device_id": "default",
    },
    "ui": {
        "app_title": "ChromaCore",
        "app_subtitle": "Universal RGB & Hardware Monitor",
        "emblem": "blood_angels",
        "dynamic_accent": True,
        "show_telemetry": True,
    },
}


def deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep copy of base with nested dicts in patch merged recursively."""
    result = copy.deepcopy(base)
    if not isinstance(patch, dict):
        return result
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on", "y"):
        return True
    if s in ("0", "false", "no", "off", "n"):
        return False
    raise ValueError(f"Invalid boolean value: {val!r}")


def _set_nested(target: Dict[str, Any], path: List[str], value: Any) -> None:
    cur = target
    for part in path[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[path[-1]] = value


def _validate_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize and clamp config values into safe bounds."""
    out = deep_merge(DEFAULT_CONFIG, cfg)

    server = out["server"]
    server["host"] = str(server.get("host") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        server["port"] = max(1, min(65535, int(server.get("port", 7860))))
    except (TypeError, ValueError):
        server["port"] = 7860

    launcher = out["launcher"]
    bmode = str(launcher.get("browser_mode") or "auto").strip().lower()
    launcher["browser_mode"] = bmode if bmode in ALLOWED_BROWSER_MODES else "auto"
    launcher["browser_path"] = str(launcher.get("browser_path") or "").strip()
    launcher["tray_enabled"] = bool(launcher.get("tray_enabled", True))

    orgb = out["backends"]["openrgb"]
    orgb["enabled"] = bool(orgb.get("enabled", True))
    orgb["host"] = str(orgb.get("host") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        orgb["port"] = max(1, min(65535, int(orgb.get("port", 6742))))
    except (TypeError, ValueError):
        orgb["port"] = 6742
    orgb["auto_launch"] = bool(orgb.get("auto_launch", True))
    orgb["exe_path"] = str(orgb.get("exe_path") or "").strip()
    orgb["default_mode"] = str(orgb.get("default_mode") or "auto").strip() or "auto"
    try:
        orgb["reconnect_interval_sec"] = max(0.5, float(orgb.get("reconnect_interval_sec", 5.0)))
    except (TypeError, ValueError):
        orgb["reconnect_interval_sec"] = 5.0

    ss = out["backends"]["steelseries"]
    ss["enabled"] = bool(ss.get("enabled", True))
    ss["core_props_path"] = str(ss.get("core_props_path") or "").strip()
    ss["address"] = str(ss.get("address") or "").strip()
    ss["keyboard_enabled"] = bool(ss.get("keyboard_enabled", True))
    ss["mouse_enabled"] = bool(ss.get("mouse_enabled", True))
    try:
        ss["heartbeat_interval_sec"] = max(1.0, float(ss.get("heartbeat_interval_sec", 10.0)))
    except (TypeError, ValueError):
        ss["heartbeat_interval_sec"] = 10.0
    keys = ss.get("keyboard_zone_keys")
    if isinstance(keys, list) and keys:
        cleaned = []
        for k in keys:
            try:
                cleaned.append(int(k))
            except (TypeError, ValueError):
                continue
        ss["keyboard_zone_keys"] = cleaned or list(DEFAULT_KEYBOARD_ZONE_KEYS)
    else:
        ss["keyboard_zone_keys"] = list(DEFAULT_KEYBOARD_ZONE_KEYS)

    tel = out["telemetry"]
    tel["enabled"] = bool(tel.get("enabled", True))
    tel["lhm_dll_path"] = str(tel.get("lhm_dll_path") or "").strip()
    try:
        tel["poll_interval_ms"] = max(100, min(10000, int(tel.get("poll_interval_ms", 500))))
    except (TypeError, ValueError):
        tel["poll_interval_ms"] = 500
    labels = tel.get("hardware_labels") or {}
    tel["hardware_labels"] = {
        "cpu_name": str(labels.get("cpu_name") or "").strip(),
        "gpu_name": str(labels.get("gpu_name") or "").strip(),
        "motherboard_name": str(labels.get("motherboard_name") or "").strip(),
        "cooler_name": str(labels.get("cooler_name") or "").strip(),
    }

    audio = out["audio"]
    audio["enabled"] = bool(audio.get("enabled", True))
    audio["device_id"] = str(audio.get("device_id") or "default").strip() or "default"

    ui = out["ui"]
    ui["app_title"] = str(ui.get("app_title") or "ChromaCore").strip() or "ChromaCore"
    ui["app_subtitle"] = str(ui.get("app_subtitle") or "Universal RGB & Hardware Monitor").strip()
    emblem = str(ui.get("emblem") or "blood_angels").strip().lower()
    ui["emblem"] = emblem if emblem in ALLOWED_EMBLEMS else "blood_angels"
    ui["dynamic_accent"] = bool(ui.get("dynamic_accent", True))
    ui["show_telemetry"] = bool(ui.get("show_telemetry", True))

    return out


def sanitize_config_for_sharing(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Strip machine-specific paths, addresses, and local hardware labels for safe sharing."""
    out = _validate_config(cfg)
    out["launcher"]["browser_path"] = ""
    out["backends"]["openrgb"]["exe_path"] = ""
    out["backends"]["steelseries"]["core_props_path"] = ""
    out["backends"]["steelseries"]["address"] = ""
    out["telemetry"]["lhm_dll_path"] = ""
    out["telemetry"]["hardware_labels"] = {
        "cpu_name": "",
        "gpu_name": "",
        "motherboard_name": "",
        "cooler_name": "",
    }
    out["audio"]["device_id"] = "default"
    return out


class ConfigManager:
    """Layered configuration manager: defaults <- config.json <- CHROMACORE_* env <- CLI overrides."""

    def __init__(
        self,
        data_dir: Optional[str] = None,
        config_path: Optional[str] = None,
        cli_overrides: Optional[Dict[str, Any]] = None,
        mock_mode: Optional[bool] = None,
    ):
        self._lock = threading.RLock()
        self.data_dir = get_user_data_dir(data_dir)
        self.config_path = (
            os.path.abspath(os.path.expanduser(config_path))
            if config_path
            else os.path.join(self.data_dir, "config.json")
        )
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)
        self._cli_overrides: Dict[str, Any] = copy.deepcopy(cli_overrides or {})
        self._cli_mock: Optional[bool] = mock_mode
        self._file_config: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.reload()

    def _read_env_overrides(self) -> Dict[str, Any]:
        env_patch: Dict[str, Any] = {}
        mapping = [
            ("CHROMACORE_HOST", ["server", "host"], str),
            ("CHROMACORE_PORT", ["server", "port"], int),
            ("CHROMACORE_BROWSER_MODE", ["launcher", "browser_mode"], str),
            ("CHROMACORE_BROWSER_PATH", ["launcher", "browser_path"], str),
            ("CHROMACORE_TRAY_ENABLED", ["launcher", "tray_enabled"], _parse_bool),
            ("CHROMACORE_OPENRGB_ENABLED", ["backends", "openrgb", "enabled"], _parse_bool),
            ("CHROMACORE_OPENRGB_HOST", ["backends", "openrgb", "host"], str),
            ("CHROMACORE_OPENRGB_PORT", ["backends", "openrgb", "port"], int),
            ("CHROMACORE_OPENRGB_EXE", ["backends", "openrgb", "exe_path"], str),
            ("CHROMACORE_STEELSERIES_ENABLED", ["backends", "steelseries", "enabled"], _parse_bool),
            ("CHROMACORE_STEELSERIES_ADDRESS", ["backends", "steelseries", "address"], str),
            ("CHROMACORE_STEELSERIES_PROPS", ["backends", "steelseries", "core_props_path"], str),
            ("CHROMACORE_LHM_DLL", ["telemetry", "lhm_dll_path"], str),
            ("CHROMACORE_TELEMETRY_ENABLED", ["telemetry", "enabled"], _parse_bool),
            ("CHROMACORE_AUDIO_DEVICE", ["audio", "device_id"], str),
            ("CHROMACORE_EMBLEM", ["ui", "emblem"], str),
        ]
        for env_key, path, caster in mapping:
            raw = os.environ.get(env_key)
            if raw is None or raw.strip() == "":
                continue
            try:
                val = caster(raw.strip())
                _set_nested(env_patch, path, val)
            except (ValueError, TypeError):
                continue
        return env_patch

    def is_mock(self) -> bool:
        with self._lock:
            if self._cli_mock is not None:
                return bool(self._cli_mock)
            raw = os.environ.get("CHROMACORE_MOCK", "").strip()
            if raw:
                try:
                    return _parse_bool(raw)
                except ValueError:
                    return False
            return False

    def set_cli_overrides(self, cli_overrides: Dict[str, Any], mock_mode: Optional[bool] = None) -> None:
        with self._lock:
            self._cli_overrides = deep_merge(self._cli_overrides, cli_overrides or {})
            if mock_mode is not None:
                self._cli_mock = mock_mode

    def reload(self) -> Dict[str, Any]:
        with self._lock:
            loaded: Dict[str, Any] = {}
            if os.path.isfile(self.config_path):
                try:
                    with open(self.config_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, dict):
                        loaded = data
                except Exception as exc:
                    print(f"[Config] Warning reading {self.config_path}: {exc}")
            self._file_config = _validate_config(loaded)
            return self.get()

    def _save_file_config_locked(self) -> None:
        tmp_path = f"{self.config_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._file_config, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self.config_path)

    def get(self) -> Dict[str, Any]:
        with self._lock:
            env_patch = self._read_env_overrides()
            merged = deep_merge(self._file_config, env_patch)
            merged = deep_merge(merged, self._cli_overrides)
            return _validate_config(merged)

    def get_file_config(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._file_config)

    def get_active_override_sources(self) -> Dict[str, bool]:
        """Indicate which override layers are actively modifying defaults."""
        env_patch = self._read_env_overrides()
        return {
            "has_config_file": os.path.isfile(self.config_path),
            "has_env_overrides": bool(env_patch),
            "has_cli_overrides": bool(self._cli_overrides) or (self._cli_mock is not None),
            "mock_mode": self.is_mock(),
        }

    def update(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            raise ValueError("Config update payload must be a JSON object.")
        with self._lock:
            merged = deep_merge(self._file_config, patch)
            self._file_config = _validate_config(merged)
            self._save_file_config_locked()
            return self.get()

    def reset_defaults(self) -> Dict[str, Any]:
        with self._lock:
            self._file_config = copy.deepcopy(DEFAULT_CONFIG)
            self._save_file_config_locked()
            return self.get()

    def export_config(self, sanitize: bool = False) -> Dict[str, Any]:
        cfg = self.get()
        if sanitize:
            return sanitize_config_for_sharing(cfg)
        return cfg

    def import_config(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("Imported configuration must be a JSON object.")
        with self._lock:
            self._file_config = _validate_config(deep_merge(DEFAULT_CONFIG, data))
            self._save_file_config_locked()
            return self.get()
