"""Microphone capture.

Records 16 kHz mono float32 audio into an in-memory buffer while active.
The buffer can be snapshotted at any time (for live partial transcription)
and returned in full when recording stops.
"""
from __future__ import annotations

import threading

import numpy as np
import sounddevice as sd


class Recorder:
    def __init__(self, sample_rate: int = 16_000, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels
        self._frames: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream: sd.InputStream | None = None

    def _callback(self, indata, frames, time_info, status):  # noqa: ANN001
        if status:
            # Overflows etc. — print but keep going.
            print(f"[recorder] {status}", flush=True)
        with self._lock:
            self._frames.append(indata.copy())

    def start(self) -> None:
        with self._lock:
            self._frames.clear()
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()

    def snapshot(self) -> np.ndarray:
        """Return the audio captured so far (without stopping)."""
        with self._lock:
            if not self._frames:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._frames, axis=0).reshape(-1).astype(np.float32)

    def stop(self) -> np.ndarray:
        """Stop recording and return the full captured audio as 1-D float32."""
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        return self.snapshot()

    @property
    def duration(self) -> float:
        return len(self.snapshot()) / self.sample_rate
