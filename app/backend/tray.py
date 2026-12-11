import os
import sys
import threading
from typing import Callable, Optional

from PIL import Image, ImageDraw

from app.backend.browser_launcher import open_dashboard_url
from app.backend.config import ConfigManager
from app.backend.paths import get_assets_dir
from app.backend.preset_manager import PresetManager
from app.backend.rgb_controller import RGBController

try:
    import pystray
    from pystray import Menu, MenuItem as item
    PYSTRAY_AVAILABLE = True
except ImportError:
    pystray = None
    Menu = None
    item = None
    PYSTRAY_AVAILABLE = False


def create_tray_icon_image(emblem: str = "blood_angels") -> Image.Image:
    """Create tray icon image matching the selected UI emblem override."""
    if emblem == "blood_angels":
        icon_path = os.path.join(get_assets_dir(), "blood_angels_logo.png")
        if os.path.isfile(icon_path):
            try:
                return Image.open(icon_path).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            except Exception:
                pass

    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if emblem == "prism":
        draw.polygon([(32, 6), (58, 52), (6, 52)], fill=(20, 24, 34, 255), outline=(0, 229, 255, 255))
        draw.polygon([(32, 16), (48, 46), (16, 46)], fill=(255, 59, 92, 220))
    else:
        draw.ellipse((4, 4, 60, 60), fill=(255, 24, 56, 90))
        draw.ellipse((12, 12, 52, 52), fill=(255, 24, 56, 255))
        draw.ellipse((20, 18, 36, 30), fill=(255, 255, 255, 200))
    return image


class SystemTrayApp:
    """Clean system tray icon with categorized Anime, 40K, and Custom preset submenus."""

    def __init__(
        self,
        config_manager: ConfigManager,
        rgb_ctrl: RGBController,
        preset_manager: PresetManager,
        on_quit: Optional[Callable[[], None]] = None,
    ):
        self.config_manager = config_manager
        self.rgb_ctrl = rgb_ctrl
        self.preset_manager = preset_manager
        self.on_quit = on_quit
        self.icon = None
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if not PYSTRAY_AVAILABLE:
            print("[SystemTray] pystray not installed; tray icon disabled.")
            return
        if sys.platform != "win32" and not os.environ.get("DISPLAY"):
            print("[SystemTray] Headless environment detected; tray icon disabled.")
            return
        if self.thread is not None and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._run, daemon=True, name="chromacore-tray")
        self.thread.start()

    def refresh_menu(self) -> None:
        if self.icon is not None and PYSTRAY_AVAILABLE:
            try:
                self.icon.menu = self._build_menu()
                self.icon.update_menu()
            except Exception:
                pass

    def _build_preset_items(self, category: str):
        presets = [p for p in self.preset_manager.list_presets() if p.get("category") == category]
        if not presets:
            return [item("(None saved)", None, enabled=False)]
        entries = []
        for p in presets:
            pid = p["id"]
            entries.append(
                item(
                    p["name"],
                    lambda icon, mi, target_id=pid: self.preset_manager.apply_preset(target_id),
                    checked=lambda mi, target_id=pid: self.rgb_ctrl.state.get("active_preset_id") == target_id,
                )
            )
        return entries

    def _toggle_power(self, icon, menu_item) -> None:
        current = bool(self.rgb_ctrl.state.get("power", True))
        self.rgb_ctrl.update_settings({"power": not current})

    def _open_dashboard(self, icon, menu_item) -> None:
        cfg = self.config_manager.get()
        host = cfg["server"]["host"]
        port = cfg["server"]["port"]
        url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        open_dashboard_url(f"http://{url_host}:{port}", cfg["launcher"])

    def _build_menu(self):
        cfg = self.config_manager.get()
        title = cfg["ui"].get("app_title") or "ChromaCore"
        return Menu(
            item(f"{title} — Active", None, enabled=False),
            item(
                "RGB Power",
                self._toggle_power,
                checked=lambda mi: bool(self.rgb_ctrl.state.get("power", True)),
            ),
            Menu.SEPARATOR,
            item("Anime Presets", Menu(*self._build_preset_items("anime"))),
            item("Warhammer 40K Presets", Menu(*self._build_preset_items("warhammer_40k"))),
            item("Custom Presets", Menu(lambda: self._build_preset_items("custom"))),
            Menu.SEPARATOR,
            item("Rescan Hardware Devices", lambda icon, mi: self.rgb_ctrl.rescan_devices()),
            item("Open Dashboard", self._open_dashboard),
            Menu.SEPARATOR,
            item("Quit ChromaCore", self._exit),
        )

    def _run(self) -> None:
        if sys.platform == "win32":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
                if h_desk:
                    user32.SetThreadDesktop(h_desk)
            except Exception as exc:
                print(f"[SystemTray] Desktop bind warning: {exc}")

        cfg = self.config_manager.get()
        emblem = cfg["ui"].get("emblem", "blood_angels")
        title = cfg["ui"].get("app_title") or "ChromaCore"
        self.icon = pystray.Icon(
            "ChromaCore",
            create_tray_icon_image(emblem),
            title,
            menu=self._build_menu(),
        )
        print("[SystemTray] System tray icon active.")
        self.icon.run()

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass

    def _exit(self, icon, menu_item) -> None:
        print("[SystemTray] Exit requested (leaving hardware LEDs as-is).")
        try:
            icon.stop()
        except Exception:
            pass
        if self.on_quit is not None:
            self.on_quit()
        else:
            self.rgb_ctrl.shutdown()
            os._exit(0)
