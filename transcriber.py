"""Whisper transcription via Apple MLX.

mlx_whisper.transcribe accepts a numpy float32 array at 16 kHz directly, so
we can feed it the in-memory mic buffer with no temp files. The first call
for a given repo downloads the weights from Hugging Face (honouring any
cached login / HF_TOKEN) and caches them under ~/.cache/huggingface.
"""
from __future__ import annotations

import threading

import numpy as np
import mlx_whisper


class Transcriber:
    def __init__(self, model: str, partial_model: str | None = None,
                 language: str | None = "en"):
        self.model = model
        self.partial_model = partial_model or model
        self.language = language
        # mlx is GPU-bound; serialise calls so partial + final don't collide.
        self._lock = threading.Lock()

    def _run(self, audio: np.ndarray, repo: str) -> str:
        if audio.size == 0:
            return ""
        opts = {}
        if self.language:
            opts["language"] = self.language
        with self._lock:
            result = mlx_whisper.transcribe(
                audio,
                path_or_hf_repo=repo,
                **opts,
            )
        return (result.get("text") or "").strip()

    def transcribe_partial(self, audio: np.ndarray) -> str:
        """Fast pass on the smaller model — used for live on-screen text."""
        return self._run(audio, self.partial_model)

    def transcribe_final(self, audio: np.ndarray) -> str:
        """High-quality pass on the main model — used for the injected text."""
        return self._run(audio, self.model)

    def warmup(self) -> None:
        """Force model download + compile with a tiny silent clip so the
        first real dictation isn't slowed by lazy loading."""
        silent = np.zeros(self.sample_rate_hint, dtype=np.float32)
        try:
            self._run(silent, self.partial_model)
            if self.model != self.partial_model:
                self._run(silent, self.model)
        except Exception as exc:  # pragma: no cover - best effort
            print(f"[transcriber] warmup skipped: {exc}", flush=True)

    sample_rate_hint = 16_000
