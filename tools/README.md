# Optional Portable Tools Directory

Place optional portable Windows binaries here if you want ChromaCore to be 100% self-contained when sending to a friend or packaging with PyInstaller:

1. **OpenRGB (Portable Windows 64-bit)**
   - Expected paths (checked automatically in order):
     - `tools/OpenRGB/OpenRGB Windows 64-bit/OpenRGB.exe`
     - `tools/OpenRGB/OpenRGB.exe`
   - If omitted, ChromaCore also searches standard system installs:
     - `C:\Program Files\OpenRGB\OpenRGB.exe`
     - `C:\Program Files (x86)\OpenRGB\OpenRGB.exe`
     - `%LOCALAPPDATA%\OpenRGB\OpenRGB.exe`
     - `PATH` (`OpenRGB.exe` / `openrgb`)
   - Or set a custom location via `config.json` (`backends.openrgb.exe_path`), `CHROMACORE_OPENRGB_EXE`, or **Settings -> Hardware Backends**.

2. **LibreHardwareMonitor Library**
   - Expected path:
     - `tools/LibreHardwareMonitor/LibreHardwareMonitorLib.dll`
   - If omitted, ChromaCore also checks `C:\Program Files\LibreHardwareMonitor\LibreHardwareMonitorLib.dll` or any path configured in `telemetry.lhm_dll_path` / `CHROMACORE_LHM_DLL`.
   - When `LibreHardwareMonitorLib.dll` is absent (or on Linux), ChromaCore falls back gracefully to `psutil` / `/proc` CPU & RAM telemetry without crashing.
