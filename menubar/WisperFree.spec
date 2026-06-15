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
    # The menu-bar app's own copy of the start/stop cues.
    (os.path.join(ROOT, "menubar", "sounds"), "sounds"),
]
for mod in ("config", "state", "model_picker", "recorder", "transcriber",
            "cleanup", "inject", "sounds", "media"):
    datas.append((os.path.join(ROOT, "experiment", f"{mod}.py"), "."))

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
# `backend` is the new cross-platform selector that permissions/loginitem import.
hiddenimports += [
    "backend", "server", "engine", "history", "settings", "loginitem",
    "permissions", "config", "state", "model_picker", "recorder", "transcriber",
    "cleanup", "inject", "sounds", "media",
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

# Sign with a stable Apple Development identity so the Accessibility / Microphone
# TCC grants survive rebuilds. Ad-hoc signing (the default) gets a new CDHash on
# every build, which silently invalidates previously-granted permissions and
# leaves the global hotkey dead. Override with WISPERFREE_CODESIGN_IDENTITY; set
# it to "-" to fall back to ad-hoc. NOTE: PyInstaller signs each bundled binary
# with this identity here, and the build script then deep re-signs the finished
# .app (PyInstaller's per-binary signing of mlx/tokenizers/etc. is fragile).
CODESIGN_IDENTITY = os.getenv(
    "WISPERFREE_CODESIGN_IDENTITY",
    "Apple Development: Simhadri Bogula (V56Z798TZH)",
)

a = Analysis(
    [os.path.join(ROOT, "menubar", "menu_app.py")],
    pathex=[ROOT, os.path.join(ROOT, "experiment"), os.path.join(ROOT, "menubar")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # PIL/Pillow is a transitive dep nothing uses at runtime (rumps draws icons
    # via AppKit's NSImage, and the app code never imports PIL). Bundling its
    # .dylibs is also fragile (PyInstaller intermittently fails to create the
    # hidden PIL/.dylibs dir during COLLECT), so drop it entirely.
    excludes=["tkinter", "PIL", "Pillow"],
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

_ENTITLEMENTS = os.path.join(ROOT, "menubar", "entitlements.plist")

exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="WisperFree", debug=False, strip=False, upx=False, console=False,
    codesign_identity=None if CODESIGN_IDENTITY == "-" else CODESIGN_IDENTITY,
    entitlements_file=None if CODESIGN_IDENTITY == "-" else _ENTITLEMENTS,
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
        "NSLocalNetworkUsageDescription":
            "Wisper Free may probe your local network to find an optional model "
            "server and audio devices. It never sends your audio or text off your Mac.",
        "NSHighResolutionCapable": True,
        "CFBundleShortVersionString": "0.1.0",
        "LSMinimumSystemVersion": "13.0",
    },
)
