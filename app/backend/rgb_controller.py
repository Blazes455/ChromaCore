import copy
import math
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from app.backend.audio_reactive import AudioReactiveEngine
from app.backend.backends.base import RGBBackend, RGBDevice, remap_rgb
from app.backend.backends.mock_backend import MockBackend
from app.backend.backends.openrgb_backend import OpenRGBBackend
from app.backend.backends.steelseries_backend import SteelSeriesBackend
from app.backend.config import ConfigManager
from app.backend.hardware_monitor import HardwareMonitor
from app.backend.state_store import StateStore, normalize_device_override, validate_state


def _hsv_to_rgb(hue_deg: float) -> Tuple[int, int, int]:
    h = (hue_deg % 360.0) / 60.0
    c = 255
    x = int(c * (1.0 - abs(h % 2.0 - 1.0)))
    if 0 <= h < 1:
        return (c, x, 0)
    if 1 <= h < 2:
        return (x, c, 0)
    if 2 <= h < 3:
        return (0, c, x)
    if 3 <= h < 4:
        return (0, x, c)
    if 4 <= h < 5:
        return (x, 0, c)
    return (c, 0, x)


def _lerp_rgb(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    k = max(0.0, min(1.0, float(t)))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * k)),
        int(round(c1[1] + (c2[1] - c1[1]) * k)),
        int(round(c1[2] + (c2[2] - c1[2]) * k)),
    )


def calculate_thermal_color(temp: float, low: float = 40.0, mid: float = 65.0, high: float = 80.0) -> Tuple[int, int, int]:
    """Convert temperature into Blue -> Cyan -> Green -> Yellow -> Red gradient using configurable thresholds."""
    low_t = float(low)
    mid_t = max(low_t + 2.0, float(mid))
    high_t = max(mid_t + 1.0, float(high))
    cool_mid = low_t + (mid_t - low_t) * 0.5

    if temp <= low_t:
        return (0, 180, 255)
    if temp <= cool_mid:
        f = (temp - low_t) / max(0.1, cool_mid - low_t)
        return _lerp_rgb((0, 180, 255), (0, 255, 110), f)
    if temp <= mid_t:
        f = (temp - cool_mid) / max(0.1, mid_t - cool_mid)
        return _lerp_rgb((0, 255, 110), (255, 205, 0), f)
    if temp <= high_t:
        f = (temp - mid_t) / max(0.1, high_t - mid_t)
        return _lerp_rgb((255, 205, 0), (255, 0, 0), f)
    return (255, 0, 0)


class RGBController:
    """Central RGB orchestrator supporting Master Sync, per-device overrides, and 6 lighting modes."""

    def __init__(
        self,
        config_manager: ConfigManager,
        state_store: StateStore,
        monitor: HardwareMonitor,
        audio_engine: AudioReactiveEngine,
        backends: Optional[List[RGBBackend]] = None,
        start_loop: bool = True,
    ):
        self._lock = threading.RLock()
        self.config_manager = config_manager
        self.state_store = state_store
        self.monitor = monitor
        self.audio_engine = audio_engine

        self.state: Dict[str, Any] = self.state_store.get_state()
        self.live_device_colors: Dict[str, Tuple[int, int, int]] = {}
        self._device_audio_envelope: Dict[str, float] = {}

        if backends is not None:
            self.backends: List[RGBBackend] = list(backends)
        elif self.config_manager.is_mock():
            self.backends = [MockBackend()]
        else:
            cfg = self.config_manager.get()
            self.backends = [
                OpenRGBBackend(cfg["backends"]["openrgb"]),
                SteelSeriesBackend(cfg["backends"]["steelseries"]),
            ]

        self._devices: List[RGBDevice] = []
        self._device_backend_map: Dict[str, RGBBackend] = {}

        self._hue: float = 0.0
        self._breath_phase: float = 0.0
        self._last_tick_time: float = time.monotonic()

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._effects_thread: Optional[threading.Thread] = None

        self.connect_and_discover()
        self._sync_audio_engine_state()
        self.step_frame(dt=0.0)

        if start_loop:
            self.start_effects_loop()

    def connect_and_discover(self) -> List[RGBDevice]:
        with self._lock:
            for backend in self.backends:
                try:
                    backend.connect()
                except Exception as exc:
                    print(f"[RGBController] Connect error on {backend.name}: {exc}")
            return self._rebuild_device_catalog_locked()

    def _rebuild_device_catalog_locked(self) -> List[RGBDevice]:
        devices: List[RGBDevice] = []
        dev_map: Dict[str, RGBBackend] = {}
        overrides = self.state.setdefault("device_overrides", {})
        changed = False

        for backend in self.backends:
            try:
                for dev in backend.get_devices():
                    devices.append(dev)
                    dev_map[dev.id] = backend
                    if dev.id not in overrides:
                        overrides[dev.id] = normalize_device_override(
                            {"split_group": dev.default_split_group},
                            default_split_group=dev.default_split_group,
                        )
                        changed = True
            except Exception as exc:
                print(f"[RGBController] Error reading devices from {backend.name}: {exc}")

        self._devices = devices
        self._device_backend_map = dev_map
        if changed:
            self.state_store.save_state(self.state, immediate=False)
        return list(devices)

    def rescan_devices(self) -> List[Dict[str, Any]]:
        with self._lock:
            for backend in self.backends:
                try:
                    backend.rescan()
                except Exception:
                    pass
            self._rebuild_device_catalog_locked()
        self.step_frame(dt=0.0)
        self._wake_event.set()
        return self.get_devices_with_state()

    def reload_config(self) -> None:
        cfg = self.config_manager.get()
        with self._lock:
            for backend in self.backends:
                if backend.name == "openrgb":
                    backend.update_config(cfg["backends"]["openrgb"])
                elif backend.name == "steelseries":
                    backend.update_config(cfg["backends"]["steelseries"])
            self.monitor.update_config(cfg["telemetry"])
            self.audio_engine.configure(
                device_id=cfg["audio"]["device_id"],
                enabled=cfg["audio"]["enabled"],
            )
            self.connect_and_discover()
        self._sync_audio_engine_state()
        self.step_frame(dt=0.0)
        self._wake_event.set()

    def _uses_audio_mode(self) -> bool:
        if not self.state.get("power", True):
            return False
        if self.state.get("mode") == "audio":
            return True
        if not self.state.get("sync_all", True):
            for dev in self._devices:
                ov = self.state.get("device_overrides", {}).get(dev.id, {})
                if ov.get("enabled", True) and not ov.get("follow_master", True) and ov.get("mode") == "audio":
                    return True
        else:
            for dev in self._devices:
                ov = self.state.get("device_overrides", {}).get(dev.id, {})
                if ov.get("enabled", True) and not ov.get("follow_master", True) and ov.get("mode") == "audio":
                    return True
        return False

    def _uses_dynamic_animation(self) -> bool:
        if not self.state.get("power", True):
            return False
        master_mode = self.state.get("mode", "static")
        if master_mode in ("breathing", "rainbow", "audio"):
            return True
        for dev in self._devices:
            ov = self.state.get("device_overrides", {}).get(dev.id, {})
            if ov.get("enabled", True) and not ov.get("follow_master", True):
                if ov.get("mode") in ("breathing", "rainbow", "audio"):
                    return True
        return False

    def _uses_thermal_mode(self) -> bool:
        if not self.state.get("power", True):
            return False
        if self.state.get("mode") == "thermal":
            return True
        for dev in self._devices:
            ov = self.state.get("device_overrides", {}).get(dev.id, {})
            if ov.get("enabled", True) and not ov.get("follow_master", True) and ov.get("mode") == "thermal":
                return True
        return False

    def _sync_audio_engine_state(self) -> None:
        self.audio_engine.ensure_running(self._uses_audio_mode())

    def start_effects_loop(self) -> None:
        if self._effects_thread is not None and self._effects_thread.is_alive():
            return
        self._stop_event.clear()
        self._effects_thread = threading.Thread(target=self._effects_worker, daemon=True, name="rgb-effects")
        self._effects_thread.start()

    def _effects_worker(self) -> None:
        self._last_tick_time = time.monotonic()
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                dt = max(0.0, min(0.5, now - self._last_tick_time))
                self._last_tick_time = now
                self.step_frame(dt=dt)

                if self._uses_dynamic_animation():
                    timeout = 0.04
                elif self._uses_thermal_mode():
                    timeout = 0.5
                else:
                    timeout = 1.0

                self._wake_event.wait(timeout=timeout)
                self._wake_event.clear()
            except Exception:
                time.sleep(0.1)

    def _compute_device_rgb(
        self,
        dev: RGBDevice,
        ov: Dict[str, Any],
        hue: float,
        breath_phase: float,
        audio_sample: Optional[Dict[str, Any]],
        thermal_temp: Optional[float],
    ) -> Tuple[int, int, int]:
        if not self.state.get("power", True):
            return (0, 0, 0)

        follow_master = bool(self.state.get("sync_all", True)) and bool(ov.get("follow_master", True))
        if follow_master:
            mode = self.state.get("mode", "static")
            c1 = self.state.get("color", {"r": 255, "g": 0, "b": 0})
            c2 = self.state.get("secondary_color", {"r": 123, "g": 44, "b": 191})
            brightness = int(self.state.get("brightness", 100))
            speed = int(self.state.get("speed", 50))
        else:
            mode = ov.get("mode", "static")
            c1 = ov.get("color", {"r": 255, "g": 0, "b": 0})
            c2 = ov.get("secondary_color", {"r": 123, "g": 44, "b": 191})
            brightness = int(ov.get("brightness", 100))
            speed = int(ov.get("speed", 50))

        rgb1 = (int(c1["r"]), int(c1["g"]), int(c1["b"]))
        rgb2 = (int(c2["r"]), int(c2["g"]), int(c2["b"]))
        mode = str(mode or "static").lower()

        if mode == "off":
            return (0, 0, 0)

        if mode == "static":
            base = rgb1
            mod_scale = 1.0
        elif mode == "breathing":
            # Keep phase responsive to device speed when overridden
            local_phase = breath_phase * (speed / 50.0) if not follow_master else breath_phase
            mod_scale = 0.15 + 0.85 * (0.5 * (1.0 + math.sin(local_phase)))
            base = rgb1
        elif mode == "rainbow":
            local_hue = (hue * (speed / 50.0)) % 360.0 if not follow_master else hue
            base = _hsv_to_rgb(local_hue)
            mod_scale = 1.0
        elif mode == "thermal":
            t_cfg = self.state.get("thermal", {})
            temp = thermal_temp if thermal_temp is not None else 45.0
            base = calculate_thermal_color(
                temp,
                low=float(t_cfg.get("low_temp", 40.0)),
                mid=float(t_cfg.get("mid_temp", 65.0)),
                high=float(t_cfg.get("high_temp", 80.0)),
            )
            mod_scale = 1.0
        elif mode in ("split", "domain_clash"):
            group = str(ov.get("split_group") or dev.default_split_group).upper()
            base = rgb1 if group == "A" else rgb2
            mod_scale = 1.0
        elif mode == "audio":
            a_cfg = self.state.get("audio", {})
            sample = audio_sample or {"level": 0.0, "bass": 0.0, "beat": False}
            sens = float(a_cfg.get("sensitivity", 1.2))
            smoothing = float(a_cfg.get("smoothing", 0.35))
            silence_thr = float(a_cfg.get("silence_threshold", 0.04))
            idle_floor = max(0.0, min(1.0, float(a_cfg.get("idle_brightness", 25)) / 100.0))
            palette_mode = str(a_cfg.get("palette_mode", "single")).lower()

            raw_level = float(sample.get("level", 0.0))
            raw_bass = float(sample.get("bass", 0.0))
            beat = bool(sample.get("beat", False))
            raw_energy = max(raw_level, raw_bass)

            if raw_energy < silence_thr:
                target_env = 0.0
            else:
                drive = (raw_bass * 0.72 + raw_level * 0.42 + (0.22 if beat else 0.0)) * sens
                target_env = max(0.0, min(1.0, drive))

            prev_env = self._device_audio_envelope.get(dev.id, target_env)
            env = prev_env * smoothing + target_env * (1.0 - smoothing)
            self._device_audio_envelope[dev.id] = env

            if env <= 0.005:
                mod_scale = idle_floor
                base = rgb1
            else:
                mod_scale = idle_floor + (1.0 - idle_floor) * env
                base = _lerp_rgb(rgb1, rgb2, env) if palette_mode == "dual" else rgb1
        else:
            base = rgb1
            mod_scale = 1.0

        cap_scale = max(0.0, min(1.0, float(ov.get("brightness_scale", 100)) / 100.0))
        final_scale = max(0.0, min(1.0, (brightness / 100.0) * mod_scale * cap_scale))
        return (
            max(0, min(255, int(round(base[0] * final_scale)))),
            max(0, min(255, int(round(base[1] * final_scale)))),
            max(0, min(255, int(round(base[2] * final_scale)))),
        )

    def step_frame(self, dt: float = 0.04) -> Dict[str, Tuple[int, int, int]]:
        """Advance animations by dt seconds, compute colors, and dispatch to enabled backends."""
        with self._lock:
            master_speed = float(self.state.get("speed", 50))
            step_units = dt * 25.0 if dt > 0 else 0.0
            if step_units > 0:
                self._hue = (self._hue + (master_speed / 50.0) * 2.2 * step_units) % 360.0
                self._breath_phase = (self._breath_phase + (master_speed / 50.0) * 0.09 * step_units) % (2.0 * math.pi)

            audio_sample = self.audio_engine.get_level() if self._uses_audio_mode() else None
            thermal_temp = (
                self.monitor.get_thermal_temp(self.state.get("thermal", {}).get("sensor_source", "auto"))
                if self._uses_thermal_mode()
                else None
            )

            applied: Dict[str, Tuple[int, int, int]] = {}
            for dev in list(self._devices):
                ov = normalize_device_override(
                    self.state.get("device_overrides", {}).get(dev.id),
                    default_split_group=dev.default_split_group,
                )
                if not ov["enabled"]:
                    # Device excluded: do NOT touch hardware so external software keeps control.
                    continue

                logical_rgb = self._compute_device_rgb(
                    dev=dev,
                    ov=ov,
                    hue=self._hue,
                    breath_phase=self._breath_phase,
                    audio_sample=audio_sample,
                    thermal_temp=thermal_temp,
                )
                self.live_device_colors[dev.id] = logical_rgb
                hw_rgb = remap_rgb(*logical_rgb, order=ov["channel_order"])
                backend = self._device_backend_map.get(dev.id)
                if backend is not None:
                    backend.apply_device_color(dev.id, hw_rgb, openrgb_mode=ov["openrgb_mode"])
                applied[dev.id] = logical_rgb

            return applied

    def update_settings(self, patch: Dict[str, Any], clear_active_preset: bool = False) -> Dict[str, Any]:
        if not isinstance(patch, dict):
            return self.get_state_snapshot()

        with self._lock:
            new_state = copy.deepcopy(self.state)
            for key in ("power", "sync_all", "mode", "color", "secondary_color", "brightness", "speed"):
                if key in patch and patch[key] is not None:
                    new_state[key] = patch[key]

            if "active_preset_id" in patch:
                new_state["active_preset_id"] = patch["active_preset_id"]
            elif clear_active_preset:
                new_state["active_preset_id"] = None

            if isinstance(patch.get("thermal"), dict):
                new_state["thermal"].update(patch["thermal"])
            for legacy_k, new_k in (("thermal_low", "low_temp"), ("thermal_mid", "mid_temp"), ("thermal_high", "high_temp")):
                if legacy_k in patch and patch[legacy_k] is not None:
                    new_state["thermal"][new_k] = patch[legacy_k]

            if isinstance(patch.get("audio"), dict):
                new_state["audio"].update(patch["audio"])

            if isinstance(patch.get("device_overrides"), dict):
                for dev_id, ov_patch in patch["device_overrides"].items():
                    existing = new_state.get("device_overrides", {}).get(dev_id, {})
                    merged = {**existing, **(ov_patch if isinstance(ov_patch, dict) else {})}
                    new_state["device_overrides"][dev_id] = normalize_device_override(merged)

            self.state = validate_state(new_state)
            self.state_store.save_state(self.state, immediate=False)

        self._sync_audio_engine_state()
        self.step_frame(dt=0.0)
        self._wake_event.set()
        return self.get_state_snapshot()

    def update_device_override(self, device_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            dev_obj = next((d for d in self._devices if d.id == device_id), None)
            default_group = dev_obj.default_split_group if dev_obj else "A"
            existing = self.state.get("device_overrides", {}).get(device_id, {})
            merged = {**existing, **(patch if isinstance(patch, dict) else {})}
            normalized = normalize_device_override(merged, default_split_group=default_group)
            self.state.setdefault("device_overrides", {})[device_id] = normalized
            self.state = validate_state(self.state)
            self.state_store.save_state(self.state, immediate=True)

        self._sync_audio_engine_state()
        self.step_frame(dt=0.0)
        self._wake_event.set()
        return self.get_device_info(device_id)

    def reset_device_override(self, device_id: str) -> Dict[str, Any]:
        with self._lock:
            dev_obj = next((d for d in self._devices if d.id == device_id), None)
            default_group = dev_obj.default_split_group if dev_obj else "A"
            self.state.setdefault("device_overrides", {})[device_id] = normalize_device_override(
                {"split_group": default_group},
                default_split_group=default_group,
            )
            self.state = validate_state(self.state)
            self.state_store.save_state(self.state, immediate=True)

        self._sync_audio_engine_state()
        self.step_frame(dt=0.0)
        self._wake_event.set()
        return self.get_device_info(device_id)

    def get_device_info(self, device_id: str) -> Dict[str, Any]:
        for item in self.get_devices_with_state():
            if item["id"] == device_id:
                return item
        ov = self.state.get("device_overrides", {}).get(device_id)
        return {"id": device_id, "override": ov, "connected": False}

    def get_devices_with_state(self) -> List[Dict[str, Any]]:
        with self._lock:
            items: List[Dict[str, Any]] = []
            for dev in self._devices:
                ov = normalize_device_override(
                    self.state.get("device_overrides", {}).get(dev.id),
                    default_split_group=dev.default_split_group,
                )
                live = self.live_device_colors.get(dev.id, (0, 0, 0))
                d = dev.to_dict()
                d["display_name"] = ov["alias"] or dev.name
                d["override"] = ov
                d["live_color"] = {"r": live[0], "g": live[1], "b": live[2]}
                items.append(d)
            return items

    def get_backend_statuses(self) -> Dict[str, Any]:
        with self._lock:
            openrgb_devices = [d for d in self._devices if d.backend == "openrgb"]
            ss_devices = [d for d in self._devices if d.backend == "steelseries"]
            if self.config_manager.is_mock():
                mock_connected = any(b.is_connected() for b in self.backends)
                return {
                    "mock": mock_connected,
                    "openrgb_connected": mock_connected,
                    "steelseries_connected": mock_connected,
                    "openrgb_led_count": sum(d.led_count for d in openrgb_devices),
                    "openrgb_device_count": len(openrgb_devices),
                    "steelseries_device_count": len(ss_devices),
                }

            orgb_ok = any(b.name == "openrgb" and b.is_connected() for b in self.backends)
            ss_ok = any(b.name == "steelseries" and b.is_connected() for b in self.backends)
            return {
                "mock": False,
                "openrgb_connected": orgb_ok,
                "steelseries_connected": ss_ok,
                "openrgb_led_count": sum(d.led_count for d in openrgb_devices),
                "openrgb_device_count": len(openrgb_devices),
                "steelseries_device_count": len(ss_devices),
            }

    def get_state_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            st = copy.deepcopy(self.state)
            st["backends"] = self.get_backend_statuses()
            return st

    def shutdown(self) -> None:
        # Gracefully halt loops and close backends WITHOUT zeroing LED colors.
        self._stop_event.set()
        self._wake_event.set()
        if self._effects_thread is not None and self._effects_thread.is_alive():
            self._effects_thread.join(timeout=1.0)
        self.audio_engine.stop()
        for backend in self.backends:
            try:
                backend.shutdown()
            except Exception:
                pass
        self.state_store.flush()
        self.monitor.close()
