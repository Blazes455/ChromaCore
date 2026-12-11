import asyncio
import os
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Body, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.backend.audio_reactive import AudioReactiveEngine
from app.backend.config import ConfigManager
from app.backend.hardware_monitor import HardwareMonitor
from app.backend.paths import get_assets_dir, get_frontend_dir
from app.backend.preset_manager import PresetManager
from app.backend.rgb_controller import RGBController
from app.backend.state_store import StateStore, normalize_device_override, validate_state


class ColorPayload(BaseModel):
    r: int
    g: int
    b: int


class SettingsPayload(BaseModel):
    power: Optional[bool] = None
    sync_all: Optional[bool] = None
    mode: Optional[str] = None
    color: Optional[Dict[str, int]] = None
    secondary_color: Optional[Dict[str, int]] = None
    brightness: Optional[int] = None
    speed: Optional[int] = None
    active_preset_id: Optional[str] = None
    thermal: Optional[Dict[str, Any]] = None
    audio: Optional[Dict[str, Any]] = None
    thermal_low: Optional[float] = None
    thermal_mid: Optional[float] = None
    thermal_high: Optional[float] = None


class ApplyPresetPayload(BaseModel):
    preset_id: str


class AudioDevicePayload(BaseModel):
    device_id: str


class ChromaCoreRuntime:
    """Dependency container tying Config, State, Hardware, Audio, RGBController, and Presets together."""

    def __init__(
        self,
        data_dir: Optional[str] = None,
        config_path: Optional[str] = None,
        cli_overrides: Optional[Dict[str, Any]] = None,
        mock_mode: Optional[bool] = None,
    ):
        self.config_manager = ConfigManager(
            data_dir=data_dir,
            config_path=config_path,
            cli_overrides=cli_overrides,
            mock_mode=mock_mode,
        )
        cfg = self.config_manager.get()
        is_mock = self.config_manager.is_mock()

        self.state_store = StateStore(data_dir=self.config_manager.data_dir)
        self.monitor = HardwareMonitor(cfg=cfg["telemetry"], mock_mode=is_mock)
        self.audio_engine = AudioReactiveEngine(
            mock_mode=is_mock,
            device_id=cfg["audio"]["device_id"],
            enabled=cfg["audio"]["enabled"],
        )
        self.rgb_ctrl = RGBController(
            config_manager=self.config_manager,
            state_store=self.state_store,
            monitor=self.monitor,
            audio_engine=self.audio_engine,
            start_loop=True,
        )
        self.preset_manager = PresetManager(
            state_store=self.state_store,
            rgb_ctrl=self.rgb_ctrl,
        )
        self.tray_app = None

    def get_full_status(self) -> Dict[str, Any]:
        return {
            "rgb": self.rgb_ctrl.get_state_snapshot(),
            "devices": self.rgb_ctrl.get_devices_with_state(),
            "audio": self.audio_engine.get_level(),
            "presets": self.preset_manager.list_presets(),
            "config": self.config_manager.get(),
            "override_sources": self.config_manager.get_active_override_sources(),
        }

    def get_ws_frame(self) -> Dict[str, Any]:
        return {
            "type": "telemetry",
            "stats": self.monitor.get_stats(),
            "rgb": self.rgb_ctrl.get_state_snapshot(),
            "devices": self.rgb_ctrl.get_devices_with_state(),
            "audio": self.audio_engine.get_level(),
        }

    def shutdown(self) -> None:
        if self.tray_app is not None:
            try:
                self.tray_app.stop()
            except Exception:
                pass
        self.rgb_ctrl.shutdown()


def create_app(runtime: Optional[ChromaCoreRuntime] = None) -> FastAPI:
    rt = runtime or ChromaCoreRuntime()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        rt.shutdown()

    app = FastAPI(title="ChromaCore RGB & Hardware Monitor", lifespan=lifespan)
    app.state.runtime = rt

    @app.get("/api/status")
    async def get_status():
        return rt.get_full_status()

    @app.get("/api/sensors")
    async def get_sensors():
        return rt.monitor.get_stats()

    @app.get("/api/devices")
    async def get_devices():
        return {"devices": rt.rgb_ctrl.get_devices_with_state()}

    @app.post("/api/devices/rescan")
    async def rescan_devices():
        devices = rt.rgb_ctrl.rescan_devices()
        return {"status": "ok", "devices": devices}

    @app.put("/api/devices/{device_id}/override")
    async def update_device_override(device_id: str, payload: Dict[str, Any] = Body(...)):
        device = rt.rgb_ctrl.update_device_override(device_id, payload)
        return {"status": "ok", "device": device}

    @app.delete("/api/devices/{device_id}/override")
    async def reset_device_override(device_id: str):
        device = rt.rgb_ctrl.reset_device_override(device_id)
        return {"status": "ok", "device": device}

    @app.post("/api/rgb/color")
    async def set_color(payload: ColorPayload):
        snapshot = rt.rgb_ctrl.update_settings(
            {
                "power": True,
                "mode": "static",
                "color": {"r": payload.r, "g": payload.g, "b": payload.b},
            },
            clear_active_preset=True,
        )
        return {"status": "ok", "rgb": snapshot}

    @app.post("/api/rgb/settings")
    async def update_settings(payload: SettingsPayload):
        data = payload.model_dump(exclude_unset=True)
        clear_preset = "active_preset_id" not in data and (
            "mode" in data or "color" in data or "secondary_color" in data
        )
        snapshot = rt.rgb_ctrl.update_settings(data, clear_active_preset=clear_preset)
        return {"status": "ok", "rgb": snapshot}

    @app.get("/api/presets")
    async def list_presets():
        presets = rt.preset_manager.list_presets()
        return {
            "presets": presets,
            "active_preset_id": rt.rgb_ctrl.state.get("active_preset_id"),
        }

    @app.post("/api/presets/apply")
    async def apply_preset(payload: ApplyPresetPayload):
        preset = rt.preset_manager.apply_preset(payload.preset_id)
        if preset is None:
            raise HTTPException(status_code=404, detail=f"Preset {payload.preset_id!r} not found")
        return {"status": "ok", "preset": preset, "rgb": rt.rgb_ctrl.get_state_snapshot()}

    @app.post("/api/presets/custom")
    async def create_custom_preset(payload: Dict[str, Any] = Body(...)):
        try:
            preset = rt.preset_manager.create_custom_preset(payload)
            if rt.tray_app is not None:
                rt.tray_app.refresh_menu()
            return {"status": "ok", "preset": preset}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.put("/api/presets/custom/{preset_id}")
    async def update_custom_preset(preset_id: str, payload: Dict[str, Any] = Body(...)):
        try:
            preset = rt.preset_manager.update_custom_preset(preset_id, payload)
            if rt.tray_app is not None:
                rt.tray_app.refresh_menu()
            return {"status": "ok", "preset": preset}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/presets/custom/{preset_id}")
    async def delete_custom_preset(preset_id: str):
        try:
            deleted = rt.preset_manager.delete_custom_preset(preset_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Custom preset {preset_id!r} not found")
        if rt.rgb_ctrl.state.get("active_preset_id") == preset_id:
            rt.rgb_ctrl.update_settings({"active_preset_id": None})
        if rt.tray_app is not None:
            rt.tray_app.refresh_menu()
        return {"status": "ok"}

    @app.get("/api/audio/devices")
    async def list_audio_devices():
        return {
            "devices": rt.audio_engine.list_devices(),
            "selected": rt.audio_engine.device_id,
            "audio": rt.audio_engine.get_level(),
        }

    @app.post("/api/audio/device")
    async def select_audio_device(payload: AudioDevicePayload):
        dev_id = rt.audio_engine.set_device(payload.device_id)
        rt.config_manager.update({"audio": {"device_id": dev_id}})
        return {"status": "ok", "device_id": dev_id, "audio": rt.audio_engine.get_level()}

    @app.get("/api/config")
    async def get_config():
        return {
            "config": rt.config_manager.get(),
            "override_sources": rt.config_manager.get_active_override_sources(),
        }

    @app.put("/api/config")
    async def update_config(payload: Dict[str, Any] = Body(...)):
        try:
            updated = rt.config_manager.update(payload)
            rt.rgb_ctrl.reload_config()
            return {"status": "ok", "config": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/config/reset")
    async def reset_config():
        updated = rt.config_manager.reset_defaults()
        rt.rgb_ctrl.reload_config()
        return {"status": "ok", "config": updated}

    @app.get("/api/config/export")
    async def export_config(
        sanitize: bool = Query(default=True),
        bundle: bool = Query(default=False),
    ):
        cfg = rt.config_manager.export_config(sanitize=sanitize)
        if not bundle:
            return cfg

        state_copy = rt.state_store.get_state()
        if sanitize:
            # Strip machine-specific device IDs when exporting a friend-ready bundle
            state_copy["device_overrides"] = {}
        custom_presets = rt.state_store.get_custom_presets()
        if sanitize:
            cleaned_presets = []
            for p in custom_presets:
                pc = dict(p)
                pc.pop("device_overrides", None)
                cleaned_presets.append(pc)
            custom_presets = cleaned_presets

        return {
            "chromacore_bundle": 1,
            "sanitized": sanitize,
            "config": cfg,
            "lighting_state": state_copy,
            "custom_presets": custom_presets,
        }

    @app.post("/api/config/import")
    async def import_config(payload: Dict[str, Any] = Body(...)):
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Import payload must be a JSON object.")

        imported_presets = 0
        try:
            if "chromacore_bundle" in payload or ("config" in payload and isinstance(payload["config"], dict)):
                cfg_data = payload.get("config") or {}
                updated_cfg = rt.config_manager.import_config(cfg_data)
                if isinstance(payload.get("custom_presets"), list):
                    existing = {p["id"]: p for p in rt.state_store.get_custom_presets()}
                    for p in payload["custom_presets"]:
                        if isinstance(p, dict) and p.get("id") and p.get("name"):
                            existing[p["id"]] = p
                            imported_presets += 1
                    rt.state_store.save_custom_presets(list(existing.values()))
                if isinstance(payload.get("lighting_state"), dict):
                    merged_state = validate_state(payload["lighting_state"])
                    rt.rgb_ctrl.update_settings(merged_state)
            else:
                updated_cfg = rt.config_manager.import_config(payload)

            rt.rgb_ctrl.reload_config()
            if rt.tray_app is not None:
                rt.tray_app.refresh_menu()
            return {
                "status": "ok",
                "config": updated_cfg,
                "imported_custom_presets": imported_presets,
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        await websocket.accept()
        send_lock = asyncio.Lock()

        async def safe_send(payload: Dict[str, Any]) -> None:
            async with send_lock:
                await websocket.send_json(payload)

        async def receive_worker():
            while True:
                try:
                    msg = await websocket.receive_json()
                    action = msg.get("action")
                    if action == "update_settings":
                        data = msg.get("data", {})
                        clear_preset = bool(msg.get("clear_active_preset", False))
                        rt.rgb_ctrl.update_settings(data, clear_active_preset=clear_preset)
                    elif action == "set_color":
                        color = msg.get("color", {})
                        rt.rgb_ctrl.update_settings(
                            {"power": True, "mode": "static", "color": color},
                            clear_active_preset=True,
                        )
                    elif action == "apply_preset":
                        pid = msg.get("preset_id")
                        if pid:
                            rt.preset_manager.apply_preset(pid)
                    elif action == "update_device_override":
                        did = msg.get("device_id")
                        if did:
                            rt.rgb_ctrl.update_device_override(did, msg.get("override", {}))
                    elif action == "reset_device_override":
                        did = msg.get("device_id")
                        if did:
                            rt.rgb_ctrl.reset_device_override(did)
                    elif action == "rescan_devices":
                        rt.rgb_ctrl.rescan_devices()

                    await safe_send(rt.get_ws_frame())
                except (WebSocketDisconnect, RuntimeError):
                    break
                except Exception:
                    break

        async def telemetry_worker():
            while True:
                try:
                    await safe_send(rt.get_ws_frame())
                    cadence = 0.08 if rt.rgb_ctrl._uses_audio_mode() else 0.25
                    await asyncio.sleep(cadence)
                except (WebSocketDisconnect, RuntimeError):
                    break
                except Exception:
                    break

        recv_task = asyncio.create_task(receive_worker())
        telemetry_task = asyncio.create_task(telemetry_worker())
        _, pending = await asyncio.wait(
            [recv_task, telemetry_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()

    assets_dir = get_assets_dir()
    frontend_dir = get_frontend_dir()

    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
    if os.path.isdir(frontend_dir):
        app.mount("/static", StaticFiles(directory=frontend_dir), name="static")

        @app.get("/")
        async def serve_index():
            return FileResponse(os.path.join(frontend_dir, "index.html"))

    return app
