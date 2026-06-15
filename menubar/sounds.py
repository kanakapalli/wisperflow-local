"""Short audio cues for record start/stop (cross-platform, fire-and-forget).

``play()`` returns immediately and never raises — a blocking call here would stall
the keyboard-listener callback (which on macOS disables the global hotkey event
tap), and a missing sound or audio device must never break dictation.

Playback path by platform:
  - macOS:   ``afplay`` (zero added latency, handles mp3 natively).
  - others:  decode with ``soundfile`` and play via ``sounddevice`` on a daemon
             thread; falls back to ``winsound`` for ``.wav`` on Windows.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

from backend import IS_MAC, IS_WINDOWS


def _default_dir() -> str:
    # In a frozen PyInstaller bundle the cues are unpacked next to the modules.
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "sounds")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")


_SOUND_DIR = _default_dir()

# Playback volume (0.0 silent .. 1.0 file level). Clamped in set_volume.
_VOLUME = 1.0


def set_dir(path: str | os.PathLike) -> None:
    """Override the directory cues load from. Ignored inside a frozen bundle."""
    global _SOUND_DIR
    if getattr(sys, "_MEIPASS", None):
        return
    _SOUND_DIR = os.fspath(path)


def set_volume(volume: float) -> None:
    """Set cue playback volume (0.0–1.0). Out-of-range values are clamped."""
    global _VOLUME
    try:
        _VOLUME = max(0.0, min(1.0, float(volume)))
    except (TypeError, ValueError):
        pass


def _play_afplay(path: str, vol: float) -> None:
    try:
        subprocess.Popen(
            ["afplay", "-v", f"{vol:.3f}", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


def _play_soundfile(path: str, vol: float) -> None:
    """Decode + play on a daemon thread so we never block the caller."""

    def _worker():
        try:
            import numpy as np
            import sounddevice as sd
            import soundfile as sf

            data, sr = sf.read(path, dtype="float32", always_2d=False)
            if vol != 1.0:
                data = (np.asarray(data) * vol).astype("float32")
            sd.play(data, sr)
            sd.wait()
        except Exception:
            # Last-resort: winsound can at least play a .wav synchronously.
            if IS_WINDOWS and path.lower().endswith(".wav"):
                try:
                    import winsound

                    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                except Exception:
                    pass

    threading.Thread(target=_worker, daemon=True).start()


def play(filename: str, volume: float | None = None) -> None:
    """Play sounds/<filename> asynchronously. Never blocks or raises.

    ``volume`` overrides the module volume for this one call (used by the
    Settings "preview" button to audition an unsaved value)."""
    path = os.path.join(_SOUND_DIR, filename)
    if not os.path.exists(path):
        return
    vol = _VOLUME if volume is None else max(0.0, min(1.0, float(volume)))
    if vol <= 0.0:
        return
    if IS_MAC:
        _play_afplay(path, vol)
    else:
        _play_soundfile(path, vol)
