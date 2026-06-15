"""Microphone capture.

Records 16 kHz mono float32 audio into an in-memory buffer while active.
The buffer can be snapshotted at any time (for live partial transcription)
and returned in full when recording stops.

IMPORTANT — one stream object, toggled IOProc:
    The PortAudio/CoreAudio `InputStream` is created ONCE (lazily, on the first
    ``start()``) and the *object* is kept until ``close()`` at quit. It is never
    re-created per dictation: repeatedly *opening + closing* a device deadlocks
    inside the macOS CoreAudio HAL (PortAudio's ``FinishStoppingStream`` blocks
    forever on a recursive mutex when a device property-change event races the
    teardown) — that froze the menu-bar app on the second dictation.

    What we DO toggle per dictation is the stream's IOProc: ``start()`` on press,
    ``stop()`` on release. macOS lights the orange microphone indicator (and lists
    the app as "using the mic") for as long as the input IOProc is running, so we
    must stop it between dictations — otherwise the mic reads as always-on after
    the first use. Start/stop on a single, already-open stream is the supported
    pattern and avoids the open/close device-reconfiguration race above. Stop is
    serialized (``_io_lock``) and never recreates the device.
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
        # Serializes IOProc start/stop so a release-stop can't race the next
        # press-start (and is held *separately* from `_lock`, which the audio
        # callback grabs — mixing them would deadlock stop against the callback).
        self._io_lock = threading.Lock()
        self._stream: sd.InputStream | None = None
        # When False the callback discards incoming audio.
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
        """Create the input stream object once (does NOT start the IOProc).

        Subsequent calls are no-ops. Starting the IOProc is left to ``start()``
        so the mic indicator only lights while actually recording."""
        if self._stream is not None:
            return
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=self.channels,
            dtype="float32",
            callback=self._callback,
        )

    def start(self) -> None:
        """Begin capturing: create the stream on first use, start its IOProc
        (lights the mic indicator), and begin buffering."""
        with self._io_lock:
            self._ensure_stream()
            with self._lock:
                self._frames.clear()
            self._capturing = True
            try:
                if self._stream is not None and self._stream.stopped:
                    self._stream.start()
            except Exception as exc:  # pragma: no cover - device hiccup
                print(f"[recorder] start failed: {exc}", flush=True)

    def snapshot(self) -> np.ndarray:
        """Return the audio captured so far (without stopping)."""
        with self._lock:
            if not self._frames:
                return np.zeros(0, dtype=np.float32)
            return np.concatenate(self._frames, axis=0).reshape(-1).astype(np.float32)

    def stop(self) -> np.ndarray:
        """Stop capturing, return the full captured audio, and pause the IOProc
        so the macOS mic indicator turns off between dictations.

        The audio is snapshotted *before* the IOProc is stopped, so stopping can
        never drop already-captured frames. The stream object is kept alive (only
        ``close()`` at quit tears it down) — we stop the IOProc on the same
        persistent stream rather than re-creating the device."""
        self._capturing = False
        audio = self.snapshot()
        with self._io_lock:
            try:
                if self._stream is not None and self._stream.active:
                    self._stream.stop()
            except Exception as exc:  # pragma: no cover - device hiccup
                print(f"[recorder] stop failed: {exc}", flush=True)
        return audio

    def close(self) -> None:
        """Tear down the persistent stream. Call once, at shutdown only."""
        self._capturing = False
        with self._io_lock:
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
