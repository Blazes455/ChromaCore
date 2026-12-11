import os
import subprocess
import sys
import webbrowser
from typing import Any, Dict, List


def _browser_candidates(mode: str, custom_path: str = "") -> List[str]:
    mode = (mode or "auto").strip().lower()
    if mode in ("none", "default"):
        return []
    if custom_path and os.path.isfile(custom_path):
        return [custom_path]

    if sys.platform != "win32":
        return []

    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
    ]
    brave_paths = [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ]

    if mode == "edge":
        return edge_paths
    if mode == "chrome":
        return chrome_paths
    if mode == "brave":
        return brave_paths
    return edge_paths + chrome_paths + brave_paths


def open_dashboard_url(url: str, launcher_cfg: Dict[str, Any]) -> bool:
    """Open dashboard URL respecting launcher.browser_mode and launcher.browser_path."""
    mode = str((launcher_cfg or {}).get("browser_mode") or "auto").strip().lower()
    if mode == "none":
        return False

    custom_path = str((launcher_cfg or {}).get("browser_path") or "").strip()
    if custom_path and os.path.isfile(custom_path):
        try:
            arg = f"--app={url}" if mode in ("auto", "edge", "chrome", "brave") else url
            subprocess.Popen([custom_path, arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            pass

    if mode != "default":
        for candidate in _browser_candidates(mode, custom_path):
            if candidate and os.path.isfile(candidate):
                try:
                    subprocess.Popen([candidate, f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except Exception:
                    continue

    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False
