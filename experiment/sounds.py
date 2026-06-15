"""Short audio cues for record start/stop, played via macOS `afplay`.

Fire-and-forget: `play()` returns immediately (afplay runs in the background) so
it never blocks the keyboard-listener callback — a blocking call there would
make the macOS event tap disable the hotkey. Failures are swallowed; a missing
sound or no audio device must never break dictation.
"""
from __future__ import annotations

import os
import subprocess
import sys


def _default_dir() -> str:
    # In a frozen PyInstaller bundle the cues are unpacked next to the modules
    # (see WisperFree.spec, which copies a `sounds/` dir to the bundle root).
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "sounds")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")


_SOUND_DIR = _default_dir()

# Playback volume passed to `afplay -v`. 1.0 is the file's own level; 0 is
# silent. afplay accepts >1.0 to amplify, but we clamp to [0, 1] in set_volume.
_VOLUME = 1.0


def set_dir(path: str | os.PathLike) -> None:
    """Override the directory cues are loaded from.

    The menu-bar app calls this to play its OWN copy (`menubar/sounds`) instead
    of the experiment one. Ignored inside a frozen bundle, where the cues live
    at one fixed bundled location.
    """
    global _SOUND_DIR
    if getattr(sys, "_MEIPASS", None):
        return
    _SOUND_DIR = os.fspath(path)


def set_volume(volume: float) -> None:
    """Set the cue playback volume (0.0–1.0). Out-of-range values are clamped."""
    global _VOLUME
    try:
        _VOLUME = max(0.0, min(1.0, float(volume)))
    except (TypeError, ValueError):
        pass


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
    try:
        subprocess.Popen(
            ["afplay", "-v", f"{vol:.3f}", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass
