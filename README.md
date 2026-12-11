# ChromaCore — Portable RGB Controller & Hardware Monitor

A focused, portable desktop RGB lighting controller and hardware monitor built on FastAPI, OpenRGB SDK, SteelSeries GameSense, WASAPI Audio Loopback, and LibreHardwareMonitor.

## Features

- **Master Sync + Per-Device Overrides**: Control your whole rig together by default, or independently configure any device (include/exclude so vendor apps can own it, custom mode/color/brightness/speed, brightness cap %, Split Group A/B, RGB/GRB/BRG/RBG/GBR/BGR channel order, OpenRGB mode, and custom alias).
- **6 Lighting Modes**: `Static`, `Breathing`, `Rainbow`, `Thermal` (configurable sensor source and temperature curve), `Split / Dual-Tone`, and `Audio Reactive` (WASAPI desktop audio loopback with single or dual-color beat pulse and silence decay).
- **24 Built-in Presets + Custom Profiles**: 10 Anime and 14 Warhammer 40K presets plus user-created custom presets that can capture per-device overrides and mode tuning.
- **Persistent State**: Restores your exact lighting state, custom presets, and device overrides from `data/state.json` on launch, and leaves hardware LEDs lit when exiting.
- **Portable & Shareable**: Zero hardcoded rig specs or personal paths — auto-discovers OpenRGB, SteelSeries GG, LibreHardwareMonitor, CPU/GPU telemetry, and browsers across machines, with full override controls via UI, `config.json`, environment variables, and CLI flags.

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Run With Simulated Hardware (`--mock`)
Try the full dashboard, per-device overrides, telemetry, and audio meter without RGB hardware:
```bash
python run_app.py --mock
```

### 3. Run With Live Hardware (Windows)
Double-click `launch_app.bat` or run:
```bash
python run_app.py
```

### 4. Silent System Tray Startup
```bash
python run_app.py --tray
python scripts/install_autostart.py    # Register Windows Startup entry
python scripts/uninstall_autostart.py  # Remove Windows Startup entry
```

---

## Sending ChromaCore to a Friend

ChromaCore is designed to run cleanly on any Windows PC:

1. **Zero Hardcoded Paths**: By default, user data (`config.json`, `state.json`, `custom_presets.json`) is stored portably inside `./data/` next to `run_app.py` (or `ChromaCore.exe`).
2. **Automatic Discovery**:
   - **OpenRGB**: Checks `tools/OpenRGB/...`, `C:\Program Files\OpenRGB\OpenRGB.exe`, `C:\Program Files (x86)\OpenRGB\OpenRGB.exe`, `%LOCALAPPDATA%\OpenRGB\OpenRGB.exe`, and `PATH`.
   - **SteelSeries GG / SSE3**: Checks `%PROGRAMDATA%\SteelSeries\GG\coreProps.json` and `SteelSeries Engine 3\coreProps.json`.
   - **LibreHardwareMonitor**: Checks `tools/LibreHardwareMonitor/LibreHardwareMonitorLib.dll` and `C:\Program Files\LibreHardwareMonitor\`.
   - **Browsers**: Tries Edge `--app`, Chrome `--app`, Brave `--app`, then the default browser.
3. **Shareable Sanitized Bundles**: Open **Settings & Overrides -> Share / Import / Export**, keep **"Sanitize machine-specific paths for sharing with a friend"** checked, and export a `.json` bundle containing your presets, branding, and lighting tuning without local machine paths. Your friend can import it directly from the same tab!

### CLI Flags & Environment Overrides

| CLI Flag | Environment Variable | Purpose |
|---|---|---|
| `--mock` | `CHROMACORE_MOCK=1` | Use simulated hardware, telemetry, and audio |
| `--host` | `CHROMACORE_HOST` | Bind host (default `127.0.0.1`) |
| `--port` | `CHROMACORE_PORT` | Server port (default `7860`) |
| `--data-dir` | `CHROMACORE_DATA_DIR` | Portable data directory |
| `--no-browser` | `CHROMACORE_BROWSER_MODE=none` | Skip launching browser window |
| `--no-tray` | `CHROMACORE_TRAY_ENABLED=false` | Disable system tray icon |
| — | `CHROMACORE_OPENRGB_HOST` / `_PORT` / `_EXE` | Override OpenRGB SDK endpoint or executable |
| — | `CHROMACORE_STEELSERIES_ADDRESS` / `_PROPS` | Override GameSense address or `coreProps.json` |
| — | `CHROMACORE_LHM_DLL` | Override `LibreHardwareMonitorLib.dll` path |
| — | `CHROMACORE_EMBLEM` | `blood_angels`, `prism`, or `none` |

See `config.example.json` for all available JSON override fields.

---

## Building a Standalone Windows Bundle (PyInstaller)

Place optional portable binaries in `tools/` (see `tools/README.md`), then build:
```bash
pyinstaller ChromaCore.spec
```
Output will be generated in `dist/ChromaCore/ChromaCore.exe`.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
