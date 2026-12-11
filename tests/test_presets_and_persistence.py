import tempfile
import unittest

from app.backend.audio_reactive import AudioReactiveEngine
from app.backend.backends.mock_backend import MockBackend
from app.backend.config import ConfigManager
from app.backend.hardware_monitor import HardwareMonitor
from app.backend.preset_manager import PresetManager
from app.backend.rgb_controller import RGBController
from app.backend.state_store import StateStore


class TestPresetsAndPersistence(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _make_stack(self):
        cfg = ConfigManager(data_dir=self.tmpdir.name, mock_mode=True)
        store = StateStore(data_dir=self.tmpdir.name, debounce_sec=0.02)
        mon = HardwareMonitor(cfg=cfg.get()["telemetry"], mock_mode=True)
        audio = AudioReactiveEngine(mock_mode=True)
        backend = MockBackend()
        ctrl = RGBController(
            config_manager=cfg,
            state_store=store,
            monitor=mon,
            audio_engine=audio,
            backends=[backend],
            start_loop=False,
        )
        pm = PresetManager(state_store=store, rgb_ctrl=ctrl)
        return ctrl, pm, store, backend

    def test_builtin_24_presets_categorized(self):
        ctrl, pm, _, _ = self._make_stack()
        try:
            presets = pm.list_presets()
            anime = [p for p in presets if p["category"] == "anime"]
            w40k = [p for p in presets if p["category"] == "warhammer_40k"]
            self.assertEqual(len(anime), 10)
            self.assertEqual(len(w40k), 14)
            self.assertEqual(len(presets), 24)
        finally:
            ctrl.shutdown()

    def test_state_persists_across_reload(self):
        ctrl, pm, _, _ = self._make_stack()
        pm.apply_preset("zoltraak")
        ctrl.update_device_override("steelseries_mouse", {"alias": "Targeting Auspex", "brightness_scale": 60})
        ctrl.shutdown()

        ctrl2, _, _, backend2 = self._make_stack()
        try:
            self.assertEqual(ctrl2.state["active_preset_id"], "zoltraak")
            self.assertEqual(ctrl2.state["color"], {"r": 255, "g": 242, "b": 140})
            self.assertEqual(ctrl2.state["device_overrides"]["steelseries_mouse"]["alias"], "Targeting Auspex")
            self.assertEqual(ctrl2.state["device_overrides"]["steelseries_mouse"]["brightness_scale"], 60)
            # Applied on boot: 255*0.6=153, 242*0.6=145, 140*0.6=84
            self.assertEqual(backend2.last_colors["steelseries_mouse"], (153, 145, 84))
        finally:
            ctrl2.shutdown()

    def test_custom_preset_crud_with_device_overrides(self):
        ctrl, pm, _, backend = self._make_stack()
        try:
            ctrl.update_settings({"mode": "static", "color": {"r": 10, "g": 200, "b": 30}})
            ctrl.update_device_override("steelseries_keyboard", {
                "follow_master": False,
                "mode": "static",
                "color": {"r": 255, "g": 0, "b": 128},
            })

            created = pm.create_custom_preset({
                "name": "Emerald + Magenta KB",
                "subtitle": "Custom Split Rig",
                "snapshot_current": True,
                "include_device_overrides": True,
            })
            self.assertEqual(created["category"], "custom")
            self.assertIn("steelseries_keyboard", created.get("device_overrides", {}))

            # Switch away to another preset
            pm.apply_preset("titus_sm2")
            self.assertEqual(backend.last_colors["openrgb_asus_prime_z490_a_0"], (0, 51, 170))

            # Re-apply custom preset and verify device override restored
            pm.apply_preset(created["id"])
            self.assertEqual(backend.last_colors["openrgb_asus_prime_z490_a_0"], (10, 200, 30))
            self.assertEqual(backend.last_colors["steelseries_keyboard"], (255, 0, 128))

            # Update custom preset
            updated = pm.update_custom_preset(created["id"], {"name": "Emerald Pro"})
            self.assertEqual(updated["name"], "Emerald Pro")

            # Builtin protection
            with self.assertRaises(PermissionError):
                pm.delete_custom_preset("red_thirst")

            # Delete custom preset
            self.assertTrue(pm.delete_custom_preset(created["id"]))
            self.assertIsNone(pm.get_preset(created["id"]))
        finally:
            ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
