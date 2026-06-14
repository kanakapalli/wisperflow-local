"""Headless hold-to-talk dictation engine for the menu-bar app.

A thin, UI-agnostic version of ``app.Dictation`` that reuses the SAME lower-level
modules (recorder, transcriber, cleanup, inject, sounds) but, instead of printing
to a terminal, reports state through callbacks and records every transcript to the
history log. The menu-bar app drives it; the original CLI app is left untouched.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

# Reuse the existing project modules (root) + sibling modules (this folder).
_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pynput import keyboard  # noqa: E402

from cleanup import Cleaner  # noqa: E402
from inject import is_trusted, paste_text  # noqa: E402
from model_picker import ensure_downloaded, resolve_repo  # noqa: E402
from recorder import Recorder  # noqa: E402
from sounds import play as play_sound  # noqa: E402
from transcriber import Transcriber  # noqa: E402

import history  # noqa: E402
from settings import get_settings  # noqa: E402

# Engine states (the menu-bar polls .state to update the icon).
IDLE = "idle"
LOADING = "loading"
RECORDING = "recording"
TRANSCRIBING = "transcribing"
ERROR = "error"


class DictationEngine:
    def __init__(self, on_state=None, on_transcript=None):
        self._on_state = on_state or (lambda s: None)
        self._on_transcript = on_transcript or (lambda t: None)

        self.state = IDLE
        self.last_text = ""
        self.last_error = ""
        self.ready = False
        self.started = False

        s = get_settings()
        self.model_repo = resolve_repo(s["model"])
        self.use_cleanup = bool(s["cleanup"])
        self.hotkey_name = s["hotkey"]
        self.language = s["language"] or None
        self.inject = bool(s["inject_text"])
        self.play_sounds = bool(s["play_sounds"])
        self.partial_interval = float(s["partial_interval"])
        from config import CONFIG

        self._sample_rate = CONFIG.sample_rate
        self._channels = CONFIG.channels
        self._ollama_model = s["ollama_model"]
        self._ollama_host = CONFIG.ollama_host

        self.recorder = Recorder(self._sample_rate, self._channels)
        self.transcriber: Transcriber | None = None
        self.cleaner: Cleaner | None = None

        self._recording = False
        self._partial_thread: threading.Thread | None = None
        self._stop_partials = threading.Event()
        self._process_lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._listener: keyboard.Listener | None = None
        self._hotkey = self._resolve_hotkey(self.hotkey_name)

    # ------------------------------------------------------------------ state
    def _set_state(self, state: str) -> None:
        self.state = state
        try:
            self._on_state(state)
        except Exception:
            pass

    def trusted(self):
        return is_trusted()

    # --------------------------------------------------------------- lifecycle
    def start(self) -> None:
        """Build models (in the background) and start the global hotkey.

        Idempotent: safe to call again (e.g. once onboarding finishes)."""
        if self.started:
            return
        self.started = True
        self._start_listener()
        threading.Thread(target=self._warmup, daemon=True).start()

    def _warmup(self) -> None:
        self._set_state(LOADING)
        try:
            # Pick up whatever model the user settled on (e.g. during onboarding).
            self.model_repo = resolve_repo(get_settings()["model"])
            self._rebuild_transcriber()
            self._rebuild_cleaner()
            self.transcriber.warmup()
            if self.cleaner:
                self.cleaner.warmup()
            self.ready = True
            self._set_state(IDLE)
            # Audible "I'm live" cue so the user knows dictation is ready.
            if self.play_sounds:
                play_sound("start.mp3")
        except Exception as exc:  # pragma: no cover - best effort
            self.last_error = str(exc)
            self._set_state(ERROR)

    def stop(self) -> None:
        self._stop_listener()
        self._recording = False
        self._stop_partials.set()
        # Tear the audio stream down off the main thread so a (rare) CoreAudio
        # stall during close can never freeze the menu / block Quit. Daemon so
        # the process can exit even if the close itself wedges.
        threading.Thread(target=self.recorder.close, daemon=True).start()

    # --------------------------------------------------------------- rebuilds
    def _rebuild_transcriber(self) -> None:
        with self._build_lock:
            model_path = ensure_downloaded(self.model_repo)
            self.transcriber = Transcriber(
                model=model_path,
                partial_model=model_path,
                language=self.language,
            )

    def _rebuild_cleaner(self) -> None:
        self.cleaner = Cleaner(
            model=self._ollama_model,
            host=self._ollama_host,
            enabled=self.use_cleanup,
        )

    def set_model(self, repo: str) -> None:
        """Switch the active model at runtime (downloads once if needed)."""
        repo = resolve_repo(repo)
        if repo == self.model_repo and self.transcriber is not None:
            return
        self.model_repo = repo

        def _swap():
            prev = self.state
            self._set_state(LOADING)
            try:
                self._rebuild_transcriber()
                self.transcriber.warmup()
                self.ready = True
                self._set_state(IDLE)
            except Exception as exc:  # pragma: no cover
                self.last_error = str(exc)
                self._set_state(ERROR)
                self._set_state(prev)

        threading.Thread(target=_swap, daemon=True).start()

    def apply_settings(self) -> None:
        """Re-read persisted settings and apply them to the running engine."""
        s = get_settings()
        self.use_cleanup = bool(s["cleanup"])
        self.language = s["language"] or None
        self.inject = bool(s["inject_text"])
        self.play_sounds = bool(s["play_sounds"])
        self.partial_interval = float(s["partial_interval"])
        self._ollama_model = s["ollama_model"]
        self._rebuild_cleaner()
        if self.cleaner and self.use_cleanup:
            threading.Thread(target=self.cleaner.warmup, daemon=True).start()

        # Model change.
        new_repo = resolve_repo(s["model"])
        if new_repo != self.model_repo:
            self.set_model(new_repo)

        # Hotkey change -> restart the listener with the new key.
        if s["hotkey"] != self.hotkey_name:
            self.hotkey_name = s["hotkey"]
            self._hotkey = self._resolve_hotkey(self.hotkey_name)
            self._stop_listener()
            self._start_listener()

    # ----------------------------------------------------------------- hotkey
    @staticmethod
    def _resolve_hotkey(name: str):
        try:
            return getattr(keyboard.Key, name)
        except AttributeError:
            return keyboard.KeyCode.from_char(name)

    def _start_listener(self) -> None:
        if self._listener is not None:
            return
        self._listener = keyboard.Listener(
            on_press=self._on_press, on_release=self._on_release
        )
        self._listener.start()

    def _stop_listener(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

    def _on_press(self, key):
        if key == self._hotkey:
            self._start_recording()

    def _on_release(self, key):
        if key == self._hotkey:
            threading.Thread(target=self._stop_and_process, daemon=True).start()

    # -------------------------------------------------------------- recording
    def _start_recording(self) -> None:
        if self._recording or not self.ready:
            return
        if self.play_sounds:
            play_sound("start.mp3")
        self._recording = True
        self._stop_partials.clear()
        self.recorder.start()
        self._set_state(RECORDING)
        self._partial_thread = threading.Thread(target=self._partial_loop, daemon=True)
        self._partial_thread.start()

    def _partial_loop(self) -> None:
        last = ""
        while not self._stop_partials.is_set():
            time.sleep(self.partial_interval)
            if self._stop_partials.is_set():
                break
            audio = self.recorder.snapshot()
            if audio.size < self._sample_rate * 0.4:
                continue
            try:
                text = self.transcriber.transcribe_partial(audio)
            except Exception:
                continue
            if text and text != last:
                last = text
                self.last_text = text  # menu can show a live preview

    def _stop_and_process(self) -> None:
        with self._process_lock:
            if not self._recording:
                return
            self._recording = False
            self._stop_partials.set()
            audio = self.recorder.stop()
            if self.play_sounds:
                play_sound("end.mp3")
            if self._partial_thread:
                self._partial_thread.join(timeout=2.0)
            self._process_audio(audio)

    def _process_audio(self, audio) -> None:
        dur = len(audio) / self._sample_rate
        if dur < 0.3:
            self._set_state(IDLE)
            return
        self._set_state(TRANSCRIBING)
        try:
            text = self.transcriber.transcribe_final(audio)
        except Exception as exc:  # pragma: no cover
            self.last_error = str(exc)
            self._set_state(ERROR)
            self._set_state(IDLE)
            return
        if not text:
            self._set_state(IDLE)
            return

        cleaned = False
        if self.cleaner and self.use_cleanup:
            new = self.cleaner.clean(text)
            cleaned = new != text
            text = new

        self.last_text = text
        history.add(text, model=self.model_repo, cleaned=cleaned)
        try:
            self._on_transcript(text)
        except Exception:
            pass

        if self.inject:
            paste_text(text)
        self._set_state(IDLE)
