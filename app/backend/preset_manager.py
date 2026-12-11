import copy
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from app.backend.paths import get_data_defaults_dir
from app.backend.rgb_controller import RGBController
from app.backend.state_store import StateStore, VALID_MODES, clamp_rgb, normalize_device_override


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (name or "preset").lower()).strip("_")
    return slug or "custom_preset"


class PresetManager:
    """Manages built-in Anime/40K presets and user-editable custom presets."""

    def __init__(self, state_store: StateStore, rgb_ctrl: RGBController):
        self._lock = threading.RLock()
        self.state_store = state_store
        self.rgb_ctrl = rgb_ctrl
        self._builtin_presets: List[Dict[str, Any]] = self._load_builtin_presets()

    def _load_builtin_presets(self) -> List[Dict[str, Any]]:
        path = os.path.join(get_data_defaults_dir(), "default_presets.json")
        if not os.path.isfile(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        out: List[Dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            preset = copy.deepcopy(item)
            preset["builtin"] = True
            preset.setdefault("sync_all", True)
            preset["color"] = clamp_rgb(preset.get("color"))
            preset["secondary_color"] = clamp_rgb(preset.get("secondary_color"), {"r": 123, "g": 44, "b": 191})
            out.append(preset)
        return out

    def list_presets(self) -> List[Dict[str, Any]]:
        with self._lock:
            builtins = copy.deepcopy(self._builtin_presets)
            customs = []
            for p in self.state_store.get_custom_presets():
                item = copy.deepcopy(p)
                item["builtin"] = False
                item["category"] = "custom"
                customs.append(item)
            return builtins + customs

    def get_preset(self, preset_id: str) -> Optional[Dict[str, Any]]:
        for p in self.list_presets():
            if p["id"] == preset_id:
                return p
        return None

    def apply_preset(self, preset_id: str) -> Optional[Dict[str, Any]]:
        preset = self.get_preset(preset_id)
        if not preset:
            return None

        patch: Dict[str, Any] = {
            "power": True,
            "mode": preset.get("mode", "static"),
            "color": preset.get("color", {"r": 255, "g": 0, "b": 0}),
            "secondary_color": preset.get("secondary_color", {"r": 123, "g": 44, "b": 191}),
            "brightness": preset.get("brightness", 100),
            "speed": preset.get("speed", 50),
            "sync_all": preset.get("sync_all", True),
            "active_preset_id": preset["id"],
        }
        if isinstance(preset.get("thermal"), dict):
            patch["thermal"] = preset["thermal"]
        if isinstance(preset.get("audio"), dict):
            patch["audio"] = preset["audio"]
        if isinstance(preset.get("device_overrides"), dict):
            patch["device_overrides"] = preset["device_overrides"]

        self.rgb_ctrl.update_settings(patch)
        return preset

    def create_custom_preset(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Preset payload must be an object.")
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("Preset name is required.")

        with self._lock:
            existing_customs = self.state_store.get_custom_presets()
            builtin_ids = {p["id"] for p in self._builtin_presets}
            custom_ids = {p["id"] for p in existing_customs}

            base_id = f"custom_{_slugify(name)}"
            pid = base_id
            suffix = 2
            while pid in builtin_ids or pid in custom_ids:
                pid = f"{base_id}_{suffix}"
                suffix += 1

            snapshot_state = self.rgb_ctrl.state_store.get_state() if payload.get("snapshot_current", True) else {}
            mode = str(payload.get("mode") or snapshot_state.get("mode") or "static").lower()
            if mode == "domain_clash":
                mode = "split"
            if mode not in VALID_MODES:
                mode = "static"

            preset: Dict[str, Any] = {
                "id": pid,
                "name": name,
                "category": "custom",
                "subtitle": str(payload.get("subtitle") or "Custom User Profile").strip(),
                "description": str(payload.get("description") or "").strip(),
                "color": clamp_rgb(payload.get("color") or snapshot_state.get("color")),
                "secondary_color": clamp_rgb(
                    payload.get("secondary_color") or snapshot_state.get("secondary_color"),
                    {"r": 123, "g": 44, "b": 191},
                ),
                "mode": mode,
                "brightness": max(0, min(100, int(payload.get("brightness", snapshot_state.get("brightness", 100))))),
                "speed": max(1, min(100, int(payload.get("speed", snapshot_state.get("speed", 50))))),
                "sync_all": bool(payload.get("sync_all", snapshot_state.get("sync_all", True))),
                "builtin": False,
                "created_at": int(time.time()),
            }

            if payload.get("include_thermal") and isinstance(snapshot_state.get("thermal"), dict):
                preset["thermal"] = copy.deepcopy(snapshot_state["thermal"])
            elif isinstance(payload.get("thermal"), dict):
                preset["thermal"] = copy.deepcopy(payload["thermal"])

            if payload.get("include_audio") and isinstance(snapshot_state.get("audio"), dict):
                preset["audio"] = copy.deepcopy(snapshot_state["audio"])
            elif isinstance(payload.get("audio"), dict):
                preset["audio"] = copy.deepcopy(payload["audio"])

            if payload.get("include_device_overrides"):
                src_overrides = payload.get("device_overrides") or snapshot_state.get("device_overrides") or {}
                preset["device_overrides"] = {
                    k: normalize_device_override(v) for k, v in src_overrides.items()
                }
            elif isinstance(payload.get("device_overrides"), dict):
                preset["device_overrides"] = {
                    k: normalize_device_override(v) for k, v in payload["device_overrides"].items()
                }

            existing_customs.append(preset)
            self.state_store.save_custom_presets(existing_customs)
            return copy.deepcopy(preset)

    def update_custom_preset(self, preset_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if any(p["id"] == preset_id for p in self._builtin_presets):
                raise PermissionError("Built-in presets cannot be modified.")
            customs = self.state_store.get_custom_presets()
            target = next((p for p in customs if p["id"] == preset_id), None)
            if target is None:
                raise KeyError(f"Custom preset {preset_id!r} not found.")

            if "name" in payload and str(payload["name"]).strip():
                target["name"] = str(payload["name"]).strip()
            if "subtitle" in payload:
                target["subtitle"] = str(payload["subtitle"] or "").strip()
            if "description" in payload:
                target["description"] = str(payload["description"] or "").strip()
            if "color" in payload:
                target["color"] = clamp_rgb(payload["color"], target.get("color"))
            if "secondary_color" in payload:
                target["secondary_color"] = clamp_rgb(payload["secondary_color"], target.get("secondary_color"))
            if "mode" in payload:
                m = str(payload["mode"]).lower()
                if m == "domain_clash":
                    m = "split"
                if m in VALID_MODES:
                    target["mode"] = m
            if "brightness" in payload:
                target["brightness"] = max(0, min(100, int(payload["brightness"])))
            if "speed" in payload:
                target["speed"] = max(1, min(100, int(payload["speed"])))
            if "sync_all" in payload:
                target["sync_all"] = bool(payload["sync_all"])
            if "device_overrides" in payload and isinstance(payload["device_overrides"], dict):
                target["device_overrides"] = {
                    k: normalize_device_override(v) for k, v in payload["device_overrides"].items()
                }

            self.state_store.save_custom_presets(customs)
            return copy.deepcopy(target)

    def delete_custom_preset(self, preset_id: str) -> bool:
        with self._lock:
            if any(p["id"] == preset_id for p in self._builtin_presets):
                raise PermissionError("Built-in presets cannot be deleted.")
            customs = self.state_store.get_custom_presets()
            new_list = [p for p in customs if p["id"] != preset_id]
            if len(new_list) == len(customs):
                return False
            self.state_store.save_custom_presets(new_list)
            return True
