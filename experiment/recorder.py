"""Microphone capture.

Records 16 kHz mono float32 audio into an in-memory buffer while active.
The buffer can be snapshotted at any time (for live partial transcription)
and returned in full when recording stops.

IMPORTANT — single persistent stream:
    The PortAudio/CoreAudio `InputStream` is opened ONCE (lazily, on the first
    ``start()``) and kept alive for the process lifetime. Recording is toggled
    with a cheap ``_capturing`` flag inside the audio callback, NOT by creating
    and tearing down a stream each time. Repeatedly opening + stopping a stream
    deadlocks inside the macOS CoreAudio HAL (PortAudio's ``FinishStoppingStream``
    blocks forever on a recursive mutex when a device property-change event races
    the stop). That deadlock is what froze the menu-bar app on the *second*
    dictation. Keep this design — only ``close()`` (at quit) tears the stream down.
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
        # When False the callback discards incoming audio (stream stays live).
        self._capturing = False

    def _callback(self, indata, frames, time_info, status):  # noqa: ANN001
        if status:
            # Overflows etc. — print but keep going.
            print(f"[recorder] {status}", flush=True)
        if not self._capturing:
            return
        with self._lock:
            self._frames.append(indata.copy())

    def _ensure_stream(self) -> None:
        """Open the persistent input stream once. Subsequent calls are no-ops."""
        if self._stream is not None:
            return
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()

    def start(self) -> None:
        """Begin capturing. Opens the stream on first use, then just flips a flag
        — never tears the stream down (see module docstring)."""
        self._ensure_stream()
        with self._lock:
            self._frames.clear()
        self._capturing = True

    def snapshot(self) -> np.ndarray:
        """Return the audio captured so far (without stopping)."""
        with self._lock:
            if not self._frames:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._frames, axis=0).reshape(-1).astype(np.float32)

    def stop(self) -> np.ndarray:
        """Stop capturing and return the full captured audio as 1-D float32.

        Cheap and non-blocking: it only flips the capture flag; the underlying
        PortAudio stream is left running so we never hit the CoreAudio teardown
        deadlock mid-session."""
        self._capturing = False
        return self.snapshot()

    def close(self) -> None:
        """Tear down the persistent stream. Call once, at shutdown only.

        Best-effort: a single clean stop/close at exit is fine; it's the
        *repeated* per-recording teardown that deadlocks CoreAudio."""
        self._capturing = False
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    @property
    def duration(self) -> float:
        return len(self.snapshot()) / self.sample_rate
