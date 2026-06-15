"""Which Whisper inference backend (and OS conveniences) this machine uses.

Two backends are supported, chosen once at import:

  - ``mlx``    — Apple MLX (``mlx_whisper``), Apple-Silicon Macs only. Fast on the
                 Mac GPU; the original/default on macOS.
  - ``faster`` — ``faster_whisper`` (CTranslate2), everywhere else (Windows,
                 Linux, Intel Macs). Runs on CPU, or NVIDIA GPU via CUDA.

The selection drives both the transcriber (which library to load) and the model
picker (which Hugging Face repos to offer — MLX-format vs CTranslate2-format).
Override with the ``WHISPER_BACKEND`` env var (``mlx`` | ``faster``) for testing
(e.g. force ``faster`` on a Mac to validate the Windows path).
"""
from __future__ import annotations

import importlib.util
import os
import platform
import sys


def _detect() -> str:
    override = os.getenv("WHISPER_BACKEND", "").strip().lower()
    if override in ("mlx",):
        return "mlx"
    if override in ("faster", "faster-whisper", "faster_whisper", "ct2"):
        return "faster"
    # Auto: MLX only makes sense on Apple Silicon with mlx_whisper installed.
    if sys.platform == "darwin" and platform.machine() == "arm64":
        try:
            if importlib.util.find_spec("mlx_whisper") is not None:
                return "mlx"
        except Exception:
            pass
    return "faster"


BACKEND = _detect()

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")
