"""Local Wispr Flow clone — hold-to-talk dictation with streaming transcription.

Flow:
    hold HOTKEY -> record mic
                -> background thread shows live partial transcripts
    release     -> final high-quality transcription
                -> optional local LLM cleanup
                -> paste into the focused app

Run:  python app.py
Stop: Ctrl+C in the terminal, or press Esc.
"""
from __future__ import annotations

import sys
import threading
import time

from pynput import keyboard

from config import CONFIG
from cleanup import Cleaner
from inject import is_trusted, paste_text
from recorder import Recorder
from sounds import play as play_sound
from transcriber import Transcriber


class Dictation:
    def __init__(self, model_path: str, partial_path: str | None = None,
                 model_label: str | None = None, use_cleanup: bool | None = None):
        # model_path / partial_path are LOCAL snapshot dirs so mlx-whisper
        # loads from disk with no Hugging Face hub round-trip.
        self.model_label = model_label or model_path
        # use_cleanup is decided at startup (the yes/no prompt). Fall back to
        # the config default when not passed (e.g. non-interactive use).
        self.use_cleanup = (
            CONFIG.use_llm_cleanup if use_cleanup is None else use_cleanup
        )
        self.recorder = Recorder(CONFIG.sample_rate, CONFIG.channels)
        self.transcriber = Transcriber(
            model=model_path,
            partial_model=partial_path or model_path,
            language=CONFIG.language,
        )
        self.cleaner = Cleaner(
            model=CONFIG.ollama_model,
            host=CONFIG.ollama_host,
            enabled=self.use_cleanup,
        )
        self._recording = False
        self._partial_thread: threading.Thread | None = None
        self._stop_partials = threading.Event()
        # Serialises dictations so a second release can't process while the
        # first is still transcribing/pasting.
        self._process_lock = threading.Lock()
        self._hotkey = self._resolve_hotkey(CONFIG.hotkey)

    # --- hotkey -----------------------------------------------------------
    @staticmethod
    def _resolve_hotkey(name: str):
        try:
            return getattr(keyboard.Key, name)
        except AttributeError:
            # Allow a single character hotkey too.
            return keyboard.KeyCode.from_char(name)

    # --- streaming partials ----------------------------------------------
    def _partial_loop(self):
        """While recording, re-transcribe the growing buffer periodically
        and print it in place. This is the 'streaming' feel — text appears
        before you release the key."""
        last = ""
        while not self._stop_partials.is_set():
            time.sleep(CONFIG.partial_interval)
            if self._stop_partials.is_set():
                break
            audio = self.recorder.snapshot()
            if audio.size < CONFIG.sample_rate * 0.4:  # need ~0.4s of audio
                continue
            text = self.transcriber.transcribe_partial(audio)
            if text and text != last:
                last = text
                sys.stdout.write("\r\033[K  … " + text)
                sys.stdout.flush()

    # --- record lifecycle -------------------------------------------------
    def _start(self):
        if self._recording:
            return
        # Cue first, then start capturing. Non-blocking so it can't stall the
        # keyboard callback (which would disable the hotkey).
        if CONFIG.play_sounds:
            play_sound("start.mp3")
        self._recording = True
        self._stop_partials.clear()
        self.recorder.start()
        print("\n🎙️  recording… (release to transcribe)", flush=True)
        self._partial_thread = threading.Thread(target=self._partial_loop, daemon=True)
        self._partial_thread.start()

    def _stop_and_process(self):
        # Runs on a worker thread (NOT the keyboard-listener callback): the
        # macOS event tap disables itself if its callback blocks for ~1s, so
        # the heavy transcribe/cleanup/paste must happen off that thread or
        # the hotkey dies after the first use.
        with self._process_lock:
            if not self._recording:
                return
            self._recording = False
            self._stop_partials.set()
            audio = self.recorder.stop()
            if CONFIG.play_sounds:
                play_sound("end.mp3")
            if self._partial_thread:
                self._partial_thread.join(timeout=2.0)
            self._process_audio(audio)

    def _process_audio(self, audio):
        dur = len(audio) / CONFIG.sample_rate
        if dur < 0.3:
            print("\r\033[K  (too short, ignored)", flush=True)
            return

        t0 = time.time()
        text = self.transcriber.transcribe_final(audio)
        t_stt = time.time() - t0

        if not text:
            print("\r\033[K  (no speech detected)", flush=True)
            return

        t1 = time.time()
        text = self.cleaner.clean(text)
        t_llm = time.time() - t1

        print(f"\r\033[K✅ {text}", flush=True)
        print(
            f"   [{dur:.1f}s audio | STT {t_stt*1000:.0f}ms"
            + (f" | LLM {t_llm*1000:.0f}ms" if self.use_cleanup else "")
            + f" | {dur/max(t_stt,1e-6):.1f}× realtime]",
            flush=True,
        )

        if CONFIG.inject_text:
            paste_text(text)

    # --- key handlers -----------------------------------------------------
    def _on_press(self, key):
        if key == self._hotkey:
            self._start()

    def _on_release(self, key):
        if key == self._hotkey:
            # Hand off to a worker thread so this callback returns immediately
            # — otherwise the slow pipeline blocks the macOS event tap and the
            # OS disables the hotkey after the first dictation.
            threading.Thread(target=self._stop_and_process, daemon=True).start()
        if key == keyboard.Key.esc:
            print("\n👋 bye")
            return False  # stops the listener

    # --- run --------------------------------------------------------------
    def run(self):
        if CONFIG.inject_text and is_trusted() is False:
            print(
                "\n⚠️  Accessibility permission is NOT granted to this app, so "
                "the global\n"
                "    hotkey and auto-paste will not work. Transcripts will be "
                "put on your\n"
                "    clipboard instead (paste with Cmd+V).\n"
                "    Fix: System Settings → Privacy & Security → Accessibility "
                "→ enable the\n"
                "    app running this (Terminal / iTerm / VS Code), then FULLY "
                "quit & reopen it.\n",
                flush=True,
            )
        print(f"Loading {self.model_label} into memory…", flush=True)
        self.transcriber.warmup()
        if self.use_cleanup:
            print(f"Loading cleanup model {CONFIG.ollama_model}…", flush=True)
            self.cleaner.warmup()
        print(
            f"Ready. Hold [{CONFIG.hotkey}] to dictate, release to inject. "
            f"Esc to quit.\nModel: {self.model_label}"
            + (f"  +  cleanup: {CONFIG.ollama_model}" if self.use_cleanup else ""),
            flush=True,
        )
        with keyboard.Listener(
            on_press=self._on_press, on_release=self._on_release
        ) as listener:
            listener.join()


def _acquire_single_instance_lock():
    """Return a held lock file if we're the only instance, else None.

    Prevents a second window (e.g. login auto-start firing while one is already
    running) from also grabbing the global hotkey — multiple listeners would
    fight over recording/paste. The lock auto-releases when the process exits.
    """
    import fcntl
    import os

    path = os.path.expanduser("~/.config/wisper-free/app.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    # Stamp our PID so the menu-bar app can identify (and offer to quit) us.
    f.write(str(os.getpid()))
    f.flush()
    return f  # caller keeps this referenced for the process lifetime


def main():
    import argparse

    from model_picker import ask_cleanup, ensure_downloaded, pick_model, resolve_repo
    from state import load_state, save_state

    _lock = _acquire_single_instance_lock()
    if _lock is None:
        print("wisper-free is already running in another window — "
              "closing this one.")
        return

    parser = argparse.ArgumentParser(
        description="Local on-device dictation.",
        epilog="With no flags, reuses the last model you chose (no prompt). "
               "Pass --model / --cleanup to set everything from the command line.",
    )
    parser.add_argument(
        "--model", metavar="REPO|NAME",
        help="model to use, e.g. 'small' or a full HF repo id; skips the picker "
             "and is remembered for next time",
    )
    cg = parser.add_mutually_exclusive_group()
    cg.add_argument("--cleanup", dest="cleanup", action="store_true", default=None,
                    help="enable local LLM cleanup (skips the yes/no prompt)")
    cg.add_argument("--no-cleanup", dest="cleanup", action="store_false",
                    help="disable local LLM cleanup (skips the yes/no prompt)")
    parser.add_argument("--pick", action="store_true",
                        help="force the interactive model picker even if one is remembered")
    parser.add_argument("--no-pick", action="store_true",
                        help="never prompt; use the remembered/config model and defaults")
    args = parser.parse_args()

    state = load_state()

    # --- which model -----------------------------------------------------
    # Precedence: explicit --model > forced picker > remembered choice >
    # interactive picker (first run) > config default.
    if args.model:
        repo = resolve_repo(args.model)
    elif args.pick:
        repo = pick_model(state.get("model") or CONFIG.whisper_model)
    elif state.get("model"):
        repo = state["model"]
    elif CONFIG.ask_model and not args.no_pick:
        repo = pick_model(CONFIG.whisper_model)
    else:
        repo = CONFIG.whisper_model
    # Remember the first (and every subsequent) selection for next launch.
    if repo != state.get("model"):
        save_state(model=repo)

    # --- whether to clean up with the local LLM (Gemma) ------------------
    # Precedence: explicit flag > remembered choice > prompt > config default.
    if args.cleanup is not None:
        use_cleanup = args.cleanup
    elif "cleanup" in state:
        use_cleanup = state["cleanup"]
    elif CONFIG.ask_cleanup and not args.no_pick:
        use_cleanup = ask_cleanup(CONFIG.use_llm_cleanup)
    else:
        use_cleanup = CONFIG.use_llm_cleanup
    if use_cleanup != state.get("cleanup"):
        save_state(cleanup=use_cleanup)

    # Download once if needed, then load from the local path (no repeated fetch).
    model_path = ensure_downloaded(repo)
    partial_path = ensure_downloaded(CONFIG.partial_model) if CONFIG.partial_model else None

    Dictation(
        model_path=model_path,
        partial_path=partial_path,
        model_label=repo,
        use_cleanup=use_cleanup,
    ).run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n👋 bye")
