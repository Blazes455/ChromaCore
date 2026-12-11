import os
import sys


def get_startup_vbs_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    os.makedirs(startup_dir, exist_ok=True)
    return os.path.join(startup_dir, "ChromaCore_Startup.vbs")


def install_autostart() -> str:
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    vbs_path = get_startup_vbs_path()

    exe_candidates = [
        os.path.join(project_root, "ChromaCore.exe"),
        os.path.join(project_root, "dist", "ChromaCore", "ChromaCore.exe"),
    ]
    bundled_exe = next((p for p in exe_candidates if os.path.isfile(p)), None)

    if bundled_exe:
        cmd_line = f'"""{bundled_exe}"" --tray"'
    else:
        python_exe = sys.executable
        pythonw_exe = python_exe.replace("python.exe", "pythonw.exe")
        if not os.path.isfile(pythonw_exe):
            pythonw_exe = python_exe
        run_script = os.path.join(project_root, "run_app.py")
        cmd_line = f'"""{pythonw_exe}"" ""{run_script}"" --tray"'

    vbs_content = (
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.CurrentDirectory = "{project_root}"\n'
        f"WshShell.Run {cmd_line}, 0, False\n"
    )

    with open(vbs_path, "w", encoding="utf-8") as f:
        f.write(vbs_content)

    print(f"[Autostart] Installed startup launcher at: {vbs_path}")
    return vbs_path


if __name__ == "__main__":
    install_autostart()
