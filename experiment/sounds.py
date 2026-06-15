"""Short audio cues for record start/stop, played via macOS `afplay`.

Fire-and-forget: `play()` returns immediately (afplay runs in the background) so
it never blocks the keyboard-listener callback — a blocking call there would
make the macOS event tap disable the hotkey. Failures are swallowed; a missing
sound or no audio device must never break dictation.
"""
from __future__ import annotations

import os
import subprocess

_SOUND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")


def play(filename: str) -> None:
    """Play sounds/<filename> asynchronously. Never blocks or raises."""
    path = os.path.join(_SOUND_DIR, filename)
    if not os.path.exists(path):
        return
    try:
        subprocess.Popen(
            ["afplay", path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass
