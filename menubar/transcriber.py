"""Whisper transcription with a backend chosen at import (see :mod:`backend`).

Shadows ``experiment/transcriber.py`` for the menu-bar app. The public surface
is identical to the original so :mod:`engine` is unchanged:

    t = Transcriber(model=<local path>, partial_model=<local path>, language="en")
    t.warmup(); t.transcribe_partial(audio); t.transcribe_final(audio)

``audio`` is a numpy float32 mono array at 16 kHz (the in-memory mic buffer) —
both backends accept it directly, so there are no temp files.

Backends:
  - ``mlx``    → ``mlx_whisper`` on the Apple-Silicon GPU.
  - ``faster`` → ``faster_whisper`` (CTranslate2) on CUDA if available, else CPU.

In both cases ``model`` / ``partial_model`` are LOCAL snapshot paths produced by
``model_picker.ensure_downloaded`` — never repo ids — so neither backend hits the
Hugging Face hub on every call.
"""
from __future__ import annotations

import threading

import numpy as np

from backend import BACKEND


class _MlxTranscriber:
    """Apple MLX backend (original macOS path)."""

    sample_rate_hint = 16_000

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
        import mlx_whisper

        opts = {}
        if self.language:
            opts["language"] = self.language
        with self._lock:
            result = mlx_whisper.transcribe(audio, path_or_hf_repo=repo, **opts)
        return (result.get("text") or "").strip()

    def transcribe_partial(self, audio: np.ndarray) -> str:
        return self._run(audio, self.partial_model)

    def transcribe_final(self, audio: np.ndarray) -> str:
        return self._run(audio, self.model)

    def warmup(self) -> None:
        silent = np.zeros(self.sample_rate_hint, dtype=np.float32)
        try:
            self._run(silent, self.partial_model)
            if self.model != self.partial_model:
                self._run(silent, self.model)
        except Exception as exc:  # pragma: no cover - best effort
            print(f"[transcriber] warmup skipped: {exc}", flush=True)


def _pick_device() -> tuple[str, str]:
    """(device, compute_type) for CTranslate2: CUDA if present, else CPU int8."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


class _FasterTranscriber:
    """faster-whisper (CTranslate2) backend — Windows / Linux / Intel Mac."""

    sample_rate_hint = 16_000

    def __init__(self, model: str, partial_model: str | None = None,
                 language: str | None = "en"):
        from faster_whisper import WhisperModel

        self.model_path = model
        self.partial_path = partial_model or model
        self.language = language
        device, compute = _pick_device()
        self._model = WhisperModel(model, device=device, compute_type=compute)
        # Reuse the same loaded model for partials unless a distinct one is set.
        if self.partial_path == self.model_path:
            self._partial = self._model
        else:
            self._partial = WhisperModel(self.partial_path, device=device,
                                         compute_type=compute)
        # CTranslate2 inference isn't safe to call concurrently on one model;
        # serialise like the MLX path so partial + final never overlap.
        self._lock = threading.Lock()

    def _run(self, model, audio: np.ndarray, beam_size: int) -> str:
        if audio.size == 0:
            return ""
        # faster-whisper wants a contiguous float32 mono array at 16 kHz.
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        with self._lock:
            segments, _info = model.transcribe(
                audio,
                language=self.language,
                beam_size=beam_size,
            )
            text = "".join(seg.text for seg in segments)
        return text.strip()

    def transcribe_partial(self, audio: np.ndarray) -> str:
        # Greedy (beam_size=1) keeps the live pass snappy.
        return self._run(self._partial, audio, beam_size=1)

    def transcribe_final(self, audio: np.ndarray) -> str:
        return self._run(self._model, audio, beam_size=5)

    def warmup(self) -> None:
        silent = np.zeros(self.sample_rate_hint, dtype=np.float32)
        try:
            self._run(self._partial, silent, beam_size=1)
            if self._partial is not self._model:
                self._run(self._model, silent, beam_size=1)
        except Exception as exc:  # pragma: no cover - best effort
            print(f"[transcriber] warmup skipped: {exc}", flush=True)


Transcriber = _MlxTranscriber if BACKEND == "mlx" else _FasterTranscriber
