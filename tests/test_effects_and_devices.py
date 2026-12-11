import tempfile
import unittest

from app.backend.audio_reactive import AudioReactiveEngine
from app.backend.backends.base import remap_rgb
from app.backend.backends.mock_backend import MockBackend
from app.backend.config import ConfigManager
from app.backend.hardware_monitor import HardwareMonitor
from app.backend.rgb_controller import RGBController, calculate_thermal_color
from app.backend.state_store import StateStore


class TestEffectsAndDevices(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.cfg = ConfigManager(data_dir=self.tmpdir.name, mock_mode=True)
        self.store = StateStore(data_dir=self.tmpdir.name, debounce_sec=0.05)
        self.monitor = HardwareMonitor(cfg=self.cfg.get()["telemetry"], mock_mode=True)
        self.audio = AudioReactiveEngine(mock_mode=True)
        self.mock_backend = MockBackend()
        self.ctrl = RGBController(
            config_manager=self.cfg,
            state_store=self.store,
            monitor=self.monitor,
            audio_engine=self.audio,
            backends=[self.mock_backend],
            start_loop=False,
        )

    def tearDown(self):
        self.ctrl.shutdown()
        self.tmpdir.cleanup()

    def test_channel_order_remapping(self):
        rgb = (10, 20, 30)
        self.assertEqual(remap_rgb(*rgb, "RGB"), (10, 20, 30))
        self.assertEqual(remap_rgb(*rgb, "GRB"), (20, 10, 30))
        self.assertEqual(remap_rgb(*rgb, "BRG"), (30, 10, 20))
        self.assertEqual(remap_rgb(*rgb, "RBG"), (10, 30, 20))
        self.assertEqual(remap_rgb(*rgb, "GBR"), (20, 30, 10))
        self.assertEqual(remap_rgb(*rgb, "BGR"), (30, 20, 10))

    def test_master_sync_vs_per_device_override_and_channel_order(self):
        self.ctrl.update_settings({
            "power": True,
            "sync_all": True,
            "mode": "static",
            "color": {"r": 200, "g": 40, "b": 10},
            "brightness": 100,
        })
        self.ctrl.update_device_override("steelseries_keyboard", {
            "follow_master": False,
            "mode": "static",
            "color": {"r": 0, "g": 100, "b": 250},
            "brightness": 100,
        })
        self.ctrl.update_device_override("openrgb_corsair_commander_core_0", {
            "channel_order": "GRB",
            "brightness_scale": 50,
        })

        # Motherboard follows master RGB (200, 40, 10)
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (200, 40, 10))
        # Keyboard uses independent color
        self.assertEqual(self.mock_backend.last_colors["steelseries_keyboard"], (0, 100, 250))
        # Corsair has 50% brightness cap -> (100, 20, 5) then GRB -> (20, 100, 5)
        self.assertEqual(self.mock_backend.last_colors["openrgb_corsair_commander_core_0"], (20, 100, 5))

    def test_excluded_device_not_written_to_backend(self):
        dev_id = "steelseries_mouse"
        self.ctrl.update_settings({"power": True, "mode": "static", "color": {"r": 12, "g": 34, "b": 56}})
        initial_count = self.mock_backend.apply_counts[dev_id]

        self.ctrl.update_device_override(dev_id, {"enabled": False})
        self.ctrl.update_settings({"color": {"r": 255, "g": 255, "b": 0}})
        self.ctrl.step_frame(dt=0.04)

        self.assertEqual(self.mock_backend.apply_counts[dev_id], initial_count)
        self.assertEqual(self.mock_backend.last_colors[dev_id], (12, 34, 56))

    def test_split_group_routing(self):
        self.ctrl.update_settings({
            "power": True,
            "sync_all": True,
            "mode": "split",
            "color": {"r": 255, "g": 0, "b": 0},
            "secondary_color": {"r": 0, "g": 120, "b": 255},
            "brightness": 100,
        })
        # Default Group A: motherboard; Group B: cooler & keyboard
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (255, 0, 0))
        self.assertEqual(self.mock_backend.last_colors["openrgb_corsair_commander_core_0"], (0, 120, 255))

        # Flip cooler to Group A
        self.ctrl.update_device_override("openrgb_corsair_commander_core_0", {"split_group": "A"})
        self.assertEqual(self.mock_backend.last_colors["openrgb_corsair_commander_core_0"], (255, 0, 0))

    def test_thermal_curve_and_sensor_sources(self):
        self.monitor.set_mock_temperature(35.0)
        self.ctrl.update_settings({
            "power": True,
            "mode": "thermal",
            "thermal": {"sensor_source": "gpu_core", "low_temp": 40.0, "mid_temp": 65.0, "high_temp": 80.0},
        })
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (0, 180, 255))

        self.monitor.set_mock_temperature(90.0)
        self.ctrl.step_frame(dt=0.04)
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (255, 0, 0))
        self.assertEqual(calculate_thermal_color(40.0, 40.0, 65.0, 80.0), (0, 180, 255))

    def test_audio_reactive_silence_decay_and_dual_palette(self):
        self.ctrl.update_settings({
            "power": True,
            "sync_all": True,
            "mode": "audio",
            "color": {"r": 200, "g": 0, "b": 0},
            "secondary_color": {"r": 0, "g": 0, "b": 200},
            "brightness": 100,
            "audio": {
                "sensitivity": 1.5,
                "smoothing": 0.0,
                "silence_threshold": 0.05,
                "idle_brightness": 20,
                "palette_mode": "dual",
            },
        })

        # Silence -> drops to 20% of primary color -> (40, 0, 0)
        self.audio.inject_test_signal(level=0.01, bass=0.01, beat=False)
        self.ctrl.step_frame(dt=0.04)
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (40, 0, 0))

        # Loud bass beat -> shifts toward secondary color at full brightness -> (0, 0, 200)
        self.audio.inject_test_signal(level=0.95, bass=0.95, beat=True)
        self.ctrl.step_frame(dt=0.04)
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (0, 0, 200))

    def test_shutdown_leaves_leds_lit(self):
        self.ctrl.update_settings({"power": True, "mode": "static", "color": {"r": 255, "g": 80, "b": 10}})
        self.ctrl.shutdown()
        self.assertTrue(self.mock_backend.shutdown_called)
        self.assertEqual(self.mock_backend.last_colors["openrgb_asus_prime_z490_a_0"], (255, 80, 10))


if __name__ == "__main__":
    unittest.main()
