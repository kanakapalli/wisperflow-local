# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Wisper Free menu-bar app.

Build from the PROJECT ROOT:
    ./.venv/bin/pyinstaller menubar/WisperFree.spec --noconfirm

Produces dist/Wisper Free.app (a menu-bar / "agent" app with no Dock icon).
The bundle is Apple-Silicon only because it embeds Apple MLX.
"""
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.getcwd())

# Bundle the recording cues and the original Python modules the menu-bar app
# imports at runtime (recorder, transcriber, cleanup, inject, config, …).
datas = [
    (os.path.join(ROOT, "sounds"), "sounds"),
]
for mod in ("config", "state", "model_picker", "recorder", "transcriber",
            "cleanup", "inject", "sounds"):
    datas.append((os.path.join(ROOT, f"{mod}.py"), "."))

binaries = []
hiddenimports = []
# MLX / whisper / huggingface ship data files and lazy imports PyInstaller
# can't see statically — collect them wholesale.
for pkg in ("mlx", "mlx_whisper", "huggingface_hub", "tokenizers",
            "sounddevice", "rumps", "numba", "llvmlite"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass
hiddenimports += collect_submodules("pynput")
# Our own flat modules (imported by name; this folder is on sys.path at runtime).
hiddenimports += [
    "server", "engine", "history", "settings", "loginitem", "permissions",
    "config", "state", "model_picker", "recorder", "transcriber",
    "cleanup", "inject", "sounds",
]
# Microphone permission API.
for pkg in ("AVFoundation", "CoreMedia", "CoreAudio"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, "menubar", "menu_app.py")],
    pathex=[ROOT, os.path.join(ROOT, "menubar")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="WisperFree", debug=False, strip=False, upx=False, console=False,
)
coll = COLLECT(
    exe, a.binaries, a.zipfiles, a.datas,
    strip=False, upx=False, name="WisperFree",
)
app = BUNDLE(
    coll,
    name="Wisper Free.app",
    icon=os.path.join(ROOT, "assets", "WisperFree.icns"),
    bundle_identifier="com.wisperfree.local",
    info_plist={
        "LSUIElement": True,                 # menu-bar only, no Dock icon
        "NSMicrophoneUsageDescription":
            "Wisper Free records your microphone to transcribe speech on-device.",
        "NSHighResolutionCapable": True,
        "CFBundleShortVersionString": "0.1.0",
        "LSMinimumSystemVersion": "13.0",
    },
)
