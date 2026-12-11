# -*- mode: python ; coding: utf-8 -*-
import os

block_cipher = None
base_dir = os.path.abspath(SPECPATH)

datas = [
    (os.path.join(base_dir, "app", "frontend"), os.path.join("app", "frontend")),
    (os.path.join(base_dir, "app", "assets"), os.path.join("app", "assets")),
    (os.path.join(base_dir, "app", "data"), os.path.join("app", "data")),
]

tools_dir = os.path.join(base_dir, "tools")
if os.path.isdir(tools_dir):
    datas.append((tools_dir, "tools"))

hidden_imports = [
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "wsproto",
    "anyio",
    "fastapi",
    "starlette",
    "starlette.staticfiles",
    "starlette.responses",
    "pydantic",
    "requests",
    "psutil",
    "PIL",
    "PIL.Image",
    "PIL.ImageDraw",
    "pystray",
    "openrgb",
    "openrgb.utils",
    "openrgb.network",
    "openrgb.client",
    "pythonnet",
    "clr_loader",
    "pyaudiowpatch",
    "app.backend.paths",
    "app.backend.config",
    "app.backend.state_store",
    "app.backend.browser_launcher",
    "app.backend.audio_reactive",
    "app.backend.hardware_monitor",
    "app.backend.rgb_controller",
    "app.backend.preset_manager",
    "app.backend.tray",
    "app.backend.server",
    "app.backend.backends",
    "app.backend.backends.base",
    "app.backend.backends.openrgb_backend",
    "app.backend.backends.steelseries_backend",
    "app.backend.backends.mock_backend",
]

a = Analysis(
    ["run_app.py"],
    pathex=[base_dir],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["unittest", "test"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ChromaCore",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    icon=os.path.join(base_dir, "app", "assets", "blood_angels_logo.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="ChromaCore",
)
