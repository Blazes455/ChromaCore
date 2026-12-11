import argparse
import sys
import threading
import time
import uvicorn

from app.backend.browser_launcher import open_dashboard_url
from app.backend.server import ChromaCoreRuntime, create_app
from app.backend.tray import SystemTrayApp


def attach_to_default_desktop() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        h_desk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if h_desk:
            user32.SetThreadDesktop(h_desk)
    except Exception as exc:
        print(f"[Launcher] Desktop attach warning: {exc}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="ChromaCore — Universal RGB & Hardware Monitor")
    parser.add_argument("--mock", action="store_true", help="Run with simulated RGB hardware, telemetry, and audio")
    parser.add_argument("--tray", action="store_true", help="Start silently in system tray without opening browser")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open dashboard browser window")
    parser.add_argument("--host", type=str, default=None, help="Override HTTP/WebSocket bind host")
    parser.add_argument("--port", type=int, default=None, help="Override HTTP/WebSocket port")
    parser.add_argument("--data-dir", type=str, default=None, help="Override portable data directory (state/config/presets)")
    parser.add_argument("--config", type=str, default=None, help="Override path to config.json")
    return parser.parse_args(argv)


def main(argv=None) -> None:
    args = parse_args(argv)
    attach_to_default_desktop()

    cli_overrides = {}
    if args.host is not None:
        cli_overrides.setdefault("server", {})["host"] = args.host
    if args.port is not None:
        cli_overrides.setdefault("server", {})["port"] = args.port
    if args.no_tray:
        cli_overrides.setdefault("launcher", {})["tray_enabled"] = False
    if args.no_browser or args.tray:
        cli_overrides.setdefault("launcher", {})["browser_mode"] = "none"

    mock_flag = True if args.mock else None

    runtime = ChromaCoreRuntime(
        data_dir=args.data_dir,
        config_path=args.config,
        cli_overrides=cli_overrides,
        mock_mode=mock_flag,
    )
    cfg = runtime.config_manager.get()
    host = cfg["server"]["host"]
    port = cfg["server"]["port"]

    print("=" * 60)
    print(f"   {cfg['ui']['app_title']} — {cfg['ui']['app_subtitle']}")
    print(f"   Mode: {'MOCK' if runtime.config_manager.is_mock() else 'LIVE HARDWARE'} | http://{host}:{port}")
    print("=" * 60)

    if cfg["launcher"].get("tray_enabled", True) and not args.no_tray:
        try:
            tray = SystemTrayApp(
                config_manager=runtime.config_manager,
                rgb_ctrl=runtime.rgb_ctrl,
                preset_manager=runtime.preset_manager,
            )
            runtime.tray_app = tray
            tray.start()
        except Exception as exc:
            print(f"[Launcher] Tray init warning: {exc}")

    if not args.tray and not args.no_browser and cfg["launcher"].get("browser_mode", "auto") != "none":
        url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        app_url = f"http://{url_host}:{port}"

        def _launch_browser():
            time.sleep(0.45)
            open_dashboard_url(app_url, cfg["launcher"])

        threading.Thread(target=_launch_browser, daemon=True).start()

    fastapi_app = create_app(runtime)
    try:
        uvicorn.run(fastapi_app, host=host, port=port, log_level="warning")
    except KeyboardInterrupt:
        pass
    finally:
        runtime.shutdown()


if __name__ == "__main__":
    main()
