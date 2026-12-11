import os
import sys
import shutil
from typing import Optional


def get_base_dir() -> str:
    """Return the application root directory across source and frozen (PyInstaller) runs."""
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return sys._MEIPASS
        return os.path.dirname(sys.executable)
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def get_writable_root_dir() -> str:
    """Return the writable root next to the executable (frozen) or project root (source)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return get_base_dir()


def get_app_dir() -> str:
    """Return app/ package directory."""
    return os.path.join(get_base_dir(), "app")


def get_assets_dir() -> str:
    """Return app/assets directory."""
    return os.path.join(get_app_dir(), "assets")


def get_frontend_dir() -> str:
    """Return app/frontend directory."""
    return os.path.join(get_app_dir(), "frontend")


def get_data_defaults_dir() -> str:
    """Return app/data directory containing bundled read-only default presets."""
    return os.path.join(get_app_dir(), "data")


def get_tools_dir() -> str:
    """Return tools directory, checking next to exe first when frozen."""
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        external_tools = os.path.join(exe_dir, "tools")
        if os.path.exists(external_tools):
            return external_tools
    return os.path.join(get_base_dir(), "tools")


def get_user_data_dir(override: Optional[str] = None) -> str:
    """Resolve writable user data directory: explicit override -> CHROMACORE_DATA_DIR -> <root>/data."""
    raw = (override or "").strip() or os.environ.get("CHROMACORE_DATA_DIR", "").strip()
    if raw:
        path = os.path.abspath(os.path.expanduser(raw))
    else:
        path = os.path.join(get_writable_root_dir(), "data")
    os.makedirs(path, exist_ok=True)
    return path


def find_openrgb_exe(override_path: str = "") -> Optional[str]:
    """Discover OpenRGB executable from explicit override, bundled tools, standard installs, or PATH."""
    candidates = []
    if override_path and override_path.strip():
        expanded = os.path.abspath(os.path.expanduser(override_path.strip()))
        candidates.append(expanded)
        if os.path.isdir(expanded):
            candidates.append(os.path.join(expanded, "OpenRGB.exe"))
            candidates.append(os.path.join(expanded, "openrgb"))

    tools_dir = get_tools_dir()
    candidates.extend([
        os.path.join(tools_dir, "OpenRGB", "OpenRGB Windows 64-bit", "OpenRGB.exe"),
        os.path.join(tools_dir, "OpenRGB", "OpenRGB.exe"),
        r"C:\Program Files\OpenRGB\OpenRGB.exe",
        r"C:\Program Files (x86)\OpenRGB\OpenRGB.exe",
    ])

    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        candidates.append(os.path.join(local_appdata, "OpenRGB", "OpenRGB.exe"))

    for binary in ("openrgb", "OpenRGB", "OpenRGB.exe"):
        found = shutil.which(binary)
        if found:
            candidates.append(found)

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def find_lhm_dll(override_path: str = "") -> Optional[str]:
    """Discover LibreHardwareMonitorLib.dll from explicit override, bundled tools, or standard installs."""
    candidates = []
    if override_path and override_path.strip():
        expanded = os.path.abspath(os.path.expanduser(override_path.strip()))
        if os.path.isdir(expanded):
            candidates.append(os.path.join(expanded, "LibreHardwareMonitorLib.dll"))
        else:
            candidates.append(expanded)

    tools_dir = get_tools_dir()
    candidates.extend([
        os.path.join(tools_dir, "LibreHardwareMonitor", "LibreHardwareMonitorLib.dll"),
        r"C:\Program Files\LibreHardwareMonitor\LibreHardwareMonitorLib.dll",
    ])

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def find_steelseries_core_props(override_path: str = "") -> Optional[str]:
    """Discover SteelSeries GameSense coreProps.json from override or standard GG/SSE3 paths."""
    candidates = []
    if override_path and override_path.strip():
        expanded = os.path.abspath(os.path.expanduser(override_path.strip()))
        if os.path.isdir(expanded):
            candidates.append(os.path.join(expanded, "coreProps.json"))
        else:
            candidates.append(expanded)

    program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData").strip() or r"C:\ProgramData"
    candidates.extend([
        os.path.join(program_data, "SteelSeries", "GG", "coreProps.json"),
        os.path.join(program_data, "SteelSeries", "SteelSeries Engine 3", "coreProps.json"),
        r"C:\ProgramData\SteelSeries\GG\coreProps.json",
        r"C:\ProgramData\SteelSeries\SteelSeries Engine 3\coreProps.json",
    ])

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None
