import os

from install_autostart import get_startup_vbs_path


def uninstall_autostart() -> bool:
    vbs_path = get_startup_vbs_path()
    if os.path.isfile(vbs_path):
        os.remove(vbs_path)
        print(f"[Autostart] Removed startup launcher: {vbs_path}")
        return True
    print(f"[Autostart] No startup launcher found at: {vbs_path}")
    return False


if __name__ == "__main__":
    uninstall_autostart()
