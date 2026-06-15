# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Wisper Free tray app on Windows.

Build from the PROJECT ROOT (in a Windows venv with menubar/requirements.txt
installed):
    .\\.venv\\Scripts\\pyinstaller menubar\\WisperFree-win.spec --noconfirm

Produces dist\\WisperFree\\WisperFree.exe — a windowed (no console) system-tray
app. It embeds faster-whisper (CTranslate2), so it runs on any x64 Windows;
NVIDIA GPUs are used automatically if the CUDA runtime is present.
"""
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.getcwd())

# Bundle the recording cues. The flat Python modules are pulled in via pathex +
# hiddenimports below (menubar/ first so its cross-platform shims win over the
# experiment originals).
datas = [
    (os.path.join(ROOT, "menubar", "sounds"), "sounds"),
]
# Shared modules that only live in experiment/ (config/state/recorder/cleanup).
for mod in ("config", "state", "recorder", "cleanup"):
    datas.append((os.path.join(ROOT, "experiment", f"{mod}.py"), "."))

binaries = []
hiddenimports = []
# faster-whisper / CTranslate2 / HF ship data files + lazy imports PyInstaller
# can't see statically — collect them wholesale. (No MLX on Windows.)
for pkg in ("faster_whisper", "ctranslate2", "huggingface_hub", "tokenizers",
            "sounddevice", "soundfile", "pystray", "PIL", "av", "onnxruntime"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass
hiddenimports += collect_submodules("pynput")
# Our own flat modules (imported by name; menubar/ + experiment/ are on sys.path
# at runtime via each module's own path bootstrap).
hiddenimports += [
    "backend", "singleinstance", "tray_app", "server", "engine", "history",
    "settings", "loginitem", "permissions", "model_picker", "transcriber",
    "inject", "sounds", "media", "config", "state", "recorder", "cleanup",
]

block_cipher = None

_ICON = os.path.join(ROOT, "assets", "WisperFree.ico")
icon = _ICON if os.path.exists(_ICON) else None

a = Analysis(
    [os.path.join(ROOT, "menubar", "tray_app.py")],
    # menubar BEFORE experiment so menubar's cross-platform modules shadow the
    # experiment originals in the frozen build, exactly as at dev runtime.
    pathex=[ROOT, os.path.join(ROOT, "menubar"), os.path.join(ROOT, "experiment")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["rumps", "AVFoundation", "mlx", "mlx_whisper"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="WisperFree", debug=False, strip=False, upx=False,
    console=False,            # windowed tray app, no console window
    icon=icon,
)
coll = COLLECT(
    exe, a.binaries, a.zipfiles, a.datas,
    strip=False, upx=False, name="WisperFree",
)
