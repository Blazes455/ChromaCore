import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app.backend.config import ConfigManager
from app.backend.paths import find_lhm_dll, find_openrgb_exe, find_steelseries_core_props


class TestConfigAndOverrides(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_layered_precedence_default_json_env_cli(self):
        cfg_path = os.path.join(self.data_dir, "config.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "server": {"port": 8111},
                    "backends": {"openrgb": {"port": 6800, "host": "10.0.0.5"}},
                    "ui": {"emblem": "prism"},
                },
                f,
            )

        with patch.dict(
            os.environ,
            {
                "CHROMACORE_PORT": "8222",
                "CHROMACORE_OPENRGB_HOST": "192.168.1.50",
                "CHROMACORE_EMBLEM": "none",
            },
            clear=False,
        ):
            cm = ConfigManager(
                data_dir=self.data_dir,
                cli_overrides={"server": {"port": 8333}},
            )
            eff = cm.get()
            # CLI overrides env & file
            self.assertEqual(eff["server"]["port"], 8333)
            # Env overrides file
            self.assertEqual(eff["backends"]["openrgb"]["host"], "192.168.1.50")
            self.assertEqual(eff["ui"]["emblem"], "none")
            # File overrides default
            self.assertEqual(eff["backends"]["openrgb"]["port"], 6800)
            # Default remains where unset
            self.assertEqual(eff["server"]["host"], "127.0.0.1")

    def test_sanitized_export_strips_machine_specific_paths(self):
        cm = ConfigManager(data_dir=self.data_dir)
        cm.update(
            {
                "launcher": {"browser_path": r"C:\Custom\browser.exe"},
                "backends": {
                    "openrgb": {"exe_path": r"D:\Tools\OpenRGB.exe", "port": 6743},
                    "steelseries": {
                        "core_props_path": r"C:\ProgramData\SteelSeries\GG\coreProps.json",
                        "address": "127.0.0.1:59999",
                    },
                },
                "telemetry": {
                    "lhm_dll_path": r"D:\Tools\LibreHardwareMonitorLib.dll",
                    "hardware_labels": {
                        "cpu_name": "My i9-11900K",
                        "gpu_name": "My RX 9070 XT",
                        "motherboard_name": "ASUS Z490-A",
                        "cooler_name": "H150i",
                    },
                },
                "audio": {"device_id": "42"},
                "ui": {"emblem": "prism", "app_title": "FriendRGB"},
            }
        )

        unsanitized = cm.export_config(sanitize=False)
        self.assertEqual(unsanitized["backends"]["openrgb"]["exe_path"], r"D:\Tools\OpenRGB.exe")
        self.assertEqual(unsanitized["audio"]["device_id"], "42")

        sanitized = cm.export_config(sanitize=True)
        self.assertEqual(sanitized["launcher"]["browser_path"], "")
        self.assertEqual(sanitized["backends"]["openrgb"]["exe_path"], "")
        self.assertEqual(sanitized["backends"]["steelseries"]["core_props_path"], "")
        self.assertEqual(sanitized["backends"]["steelseries"]["address"], "")
        self.assertEqual(sanitized["telemetry"]["lhm_dll_path"], "")
        self.assertEqual(
            sanitized["telemetry"]["hardware_labels"],
            {"cpu_name": "", "gpu_name": "", "motherboard_name": "", "cooler_name": ""},
        )
        self.assertEqual(sanitized["audio"]["device_id"], "default")
        # Non-machine preferences preserved
        self.assertEqual(sanitized["backends"]["openrgb"]["port"], 6743)
        self.assertEqual(sanitized["ui"]["emblem"], "prism")
        self.assertEqual(sanitized["ui"]["app_title"], "FriendRGB")

    def test_import_validation_and_persistence(self):
        cm = ConfigManager(data_dir=self.data_dir)
        with self.assertRaises(ValueError):
            cm.import_config(["not", "a", "dict"])

        cm.import_config({"ui": {"app_title": "ImportedCore", "emblem": "prism"}, "server": {"port": 9001}})
        reloaded = ConfigManager(data_dir=self.data_dir)
        self.assertEqual(reloaded.get()["ui"]["app_title"], "ImportedCore")
        self.assertEqual(reloaded.get()["ui"]["emblem"], "prism")
        self.assertEqual(reloaded.get()["server"]["port"], 9001)

    def test_path_discovery_overrides(self):
        fake_openrgb = os.path.join(self.data_dir, "OpenRGB.exe")
        with open(fake_openrgb, "w", encoding="utf-8") as f:
            f.write("stub")

        lhm_dir = os.path.join(self.data_dir, "lhm")
        os.makedirs(lhm_dir, exist_ok=True)
        fake_dll = os.path.join(lhm_dir, "LibreHardwareMonitorLib.dll")
        with open(fake_dll, "w", encoding="utf-8") as f:
            f.write("stub")

        fake_props = os.path.join(self.data_dir, "coreProps.json")
        with open(fake_props, "w", encoding="utf-8") as f:
            f.write('{"address": "127.0.0.1:50000"}')

        self.assertEqual(find_openrgb_exe(fake_openrgb), os.path.abspath(fake_openrgb))
        self.assertEqual(find_lhm_dll(lhm_dir), os.path.abspath(fake_dll))
        self.assertEqual(find_steelseries_core_props(fake_props), os.path.abspath(fake_props))


if __name__ == "__main__":
    unittest.main()
