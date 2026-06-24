"""Wisper Free menu-bar app (Tier 1).

A 🎙️ icon lives in the macOS menu bar. Clicking it drops down:

    Status: …                (live engine state)
    Model ▸                  (toggle which Whisper model is active)
    ─────
    History                  (opens the transcript-history screen in the browser)
    Settings                 (opens the settings screen in the browser)
    ─────
    Refresh                  (re-grab the hotkey / clear a stuck recording)
    Logout                   (sign out / reset local preferences)
    Quit

The heavy lifting (record → transcribe → cleanup → paste) is done by
``menubar.engine.DictationEngine``, which reuses the original project modules.
Nothing in the existing CLI app is modified.

Run:  python -m menubar.menu_app
"""
from __future__ import annotations

import atexit
import fcntl
import os
import signal
import subprocess
import sys
import webbrowser
from pathlib import Path

import pyperclip
import rumps

# Make both the original modules (../experiment: config, state, …) and this
# folder (server, engine, …) importable, whether run via `python -m
# menubar.menu_app`, `python menubar/menu_app.py`, or from a PyInstaller bundle.
_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent / "experiment"), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from model_picker import MODELS, resolve_repo  # noqa: E402
from state import load_state, save_state  # noqa: E402

import history  # noqa: E402
import server  # noqa: E402
from engine import (  # noqa: E402
    ERROR,
    IDLE,
    LOADING,
    RECORDING,
    TRANSCRIBING,
    DictationEngine,
)

# Menu-bar title per engine state (emoji = the icon you see in the bar).
_TITLE = {
    IDLE: "🎙️",
    LOADING: "⏳",
    RECORDING: "🔴",
    TRANSCRIBING: "✍️",
    ERROR: "⚠️",
}
_STATUS_LABEL = {
    IDLE: "Ready — hold your hotkey to talk",
    LOADING: "Loading model…",
    RECORDING: "Recording…",
    TRANSCRIBING: "Transcribing…",
    ERROR: "Error (see Settings)",
}

_LOCK_PATH = os.path.expanduser("~/.config/wisper-free/app.lock")


def _app_bundle_path():
    """Path to the .app bundle when frozen (PyInstaller), else None (dev run)."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable)
    for p in (exe, *exe.parents):
        if p.suffix == ".app":
            return str(p)
    return None


# The acquired lock file handle is kept module-global so it lives for the whole
# process and so the atexit/signal handlers can release it on any exit path.
_lock_file = None


def _acquire_single_instance_lock():
    """Hold a lock so the menu-bar app and the CLI app can't both grab the
    global hotkey at once (they'd fight over recording/paste).

    Returns the held file object on success, or None if another live process
    already holds it (its PID was written into the file, so the caller can show
    a recoverable message)."""
    global _lock_file
    os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
    f = open(_LOCK_PATH, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    # We own it: stamp our PID so a future conflicting launch can identify us.
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    _lock_file = f
    atexit.register(_release_single_instance_lock)
    return f


def _release_single_instance_lock():
    """Drop the lock and clear our PID. Safe to call multiple times."""
    global _lock_file
    if _lock_file is None:
        return
    try:
        _lock_file.seek(0)
        _lock_file.truncate()
        fcntl.flock(_lock_file, fcntl.LOCK_UN)
        _lock_file.close()
    except Exception:
        pass
    _lock_file = None


def _lock_holder_pid():
    """PID currently recorded in the lock file, or None if unreadable/empty."""
    try:
        with open(_LOCK_PATH) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


class WisperFreeApp(rumps.App):
    def __init__(self):
        super().__init__("🎙️", quit_button=None)
        self._url = server.start()  # base URL set fully once engine exists

        self.status_item = rumps.MenuItem("Starting…")
        self.status_item.set_callback(None)  # non-clickable

        self.model_menu = rumps.MenuItem("Model")
        self._model_items = {}
        saved_model = resolve_repo(load_state().get("model", MODELS[0]["repo"] if MODELS else ""))
        for m in MODELS:
            item = rumps.MenuItem(
                f'{m["label"]}  ({m["size"]})', callback=self._on_pick_model
            )
            item.repo = m["repo"]
            item.state = 1 if m["repo"] == saved_model else 0
            self._model_items[m["repo"]] = item
            self.model_menu.add(item)

        self.menu = [
            self.status_item,
            None,
            self.model_menu,
            None,
            rumps.MenuItem("Copy Last Transcript", callback=self._copy_last_transcript),
            rumps.MenuItem("History", callback=self._open_dashboard),
            rumps.MenuItem("Settings", callback=self._open_settings),
            rumps.MenuItem("Setup Guide…", callback=self._open_onboarding),
            None,
            rumps.MenuItem("Refresh", callback=self._refresh_engine),
            rumps.MenuItem("Logout", callback=self._logout),
            rumps.MenuItem("Quit", callback=self._quit),
        ]

        self.engine = DictationEngine()
        server._Ctx.engine = self.engine  # let Settings POST apply live

        # macOS only re-evaluates Accessibility trust for the global-hotkey event
        # tap when the process (re)launches. So if we start up untrusted, watch
        # for the grant and relaunch ourselves the moment it lands — otherwise
        # the hotkey stays dead until the user manually quits & reopens.
        self._relaunching = False

        if load_state().get("onboarded"):
            # Returning user: start the engine now (loads the model, grabs the
            # hotkey).
            self.engine.start()
        else:
            # First launch: run onboarding. The engine is started — with the
            # model the user picks there — once onboarding finishes (server.py),
            # so we don't download the default model before they've chosen.
            webbrowser.open(f"{self._url}/onboarding")

        # Poll engine state on the main thread (AppKit-safe) and reflect it.
        self._poller = rumps.Timer(self._refresh, 0.4)
        self._poller.start()

    # ------------------------------------------------------------- UI refresh
    def _refresh(self, _timer=None):
        self._check_accessibility_grant()

        state = self.engine.state
        self.title = _TITLE.get(state, "🎙️")
        label = _STATUS_LABEL.get(state, "")
        if state == ERROR and self.engine.last_error:
            label = f"Error: {self.engine.last_error[:40]}"
        self.status_item.title = label

    # --------------------------------------------------------------- handlers
    def _on_pick_model(self, sender):
        for repo, item in self._model_items.items():
            item.state = 1 if item is sender else 0
        save_state(model=sender.repo)
        self.engine.set_model(sender.repo)

    def _copy_last_transcript(self, _):
        """Put the most recent transcript back on the clipboard for a manual
        paste (handy when the auto-paste landed in the wrong field, or you want
        to reuse the last thing you dictated)."""
        entries = history.all_entries(newest_first=True)
        text = entries[0]["text"] if entries else ""
        if not text:
            rumps.notification("Wisper Free", "", "No transcripts yet.")
            return
        try:
            pyperclip.copy(text)
        except Exception as exc:
            rumps.notification("Wisper Free", "Couldn't copy", str(exc))
            return
        preview = text if len(text) <= 60 else text[:57] + "…"
        rumps.notification("Wisper Free", "Copied last transcript", preview)

    def _open_dashboard(self, _):
        webbrowser.open(f"{self._url}/dashboard")

    def _refresh_engine(self, _):
        """Re-grab the hotkey and clear any stuck recording state."""
        try:
            self.engine.apply_settings()
            self.engine.restart_listener()
            rumps.notification("Wisper Free", "", "Refreshed — hotkey is ready.")
        except Exception as exc:
            rumps.notification("Wisper Free", "Refresh failed", str(exc))

    def _open_settings(self, _):
        webbrowser.open(f"{self._url}/settings")

    def _open_onboarding(self, _):
        webbrowser.open(f"{self._url}/onboarding")

    def _logout(self, _):
        win = rumps.Window(
            title="Sign out",
            message="Accounts/cloud sync aren't enabled in this local build.\n"
                    "Sign out clears your saved preferences (model, hotkey, "
                    "settings). Your transcript history is kept.\n\nProceed?",
            ok="Sign out",
            cancel="Cancel",
            dimensions=(0, 0),
        )
        if win.run().clicked:
            # Reset persisted preferences but preserve history (separate file).
            try:
                from state import STATE_PATH

                if os.path.exists(STATE_PATH):
                    os.remove(STATE_PATH)
            except Exception:
                pass

    def _quit(self, _):
        try:
            self.engine.stop()
        except Exception:
            pass
        _release_single_instance_lock()
        rumps.quit_application()

    # ----------------------------------------------------------- permissions
    def _check_accessibility_grant(self):
        """The global-hotkey event tap only works if it was created by a trusted
        process. If the engine's tap was created while untrusted (e.g. during
        onboarding) and Accessibility is now granted, relaunch once so the new
        process creates a live tap. Driven by the tap's own trust state — not a
        latched flag — so it fires whether the grant landed before or after the
        engine started."""
        if self._relaunching:
            return
        if not getattr(self.engine, "started", False):
            return  # tap not created yet; nothing to fix
        if self.engine.hotkey_tap_dead() and self.engine.trusted() is True:
            self._relaunch_for_accessibility()

    def _relaunch_for_accessibility(self):
        app = _app_bundle_path()
        if app is None:
            # Dev run (not a .app bundle): can't relaunch ourselves cleanly, so
            # the user must quit & reopen once for the hotkey to take effect.
            return
        self._relaunching = True
        # Reopen only AFTER this process has fully exited, so the new instance
        # never races the single-instance lock (which produced the spurious
        # "already running" alert). Poll our own PID, then open the bundle.
        pid = os.getpid()
        subprocess.Popen([
            "/bin/sh", "-c",
            f'while /bin/kill -0 {pid} 2>/dev/null; do sleep 0.2; done; '
            f'sleep 0.3; /usr/bin/open "{app}"',
        ])
        self._quit(None)


def main():
    lock = _acquire_single_instance_lock()
    if lock is None:
        _handle_existing_instance()
        return
    # An unclean exit (SIGTERM from the "Quit the other instance" button below,
    # or a crash) should still free the lock for the next launch.
    signal.signal(signal.SIGTERM, lambda *_: (_release_single_instance_lock(), os._exit(0)))
    WisperFreeApp().run()


def _handle_existing_instance():
    """Another copy already holds the hotkey lock. It's a menu-bar app with no
    Dock icon, so guide the user to it — and offer to quit it (we know its PID)
    so this launch can take over."""
    pid = _lock_holder_pid()
    other_alive = pid is not None and _pid_alive(pid)
    if other_alive:
        resp = rumps.alert(
            "Wisper Free is already running",
            "It runs in the menu bar (the 🎙️ icon, top-right) with no Dock icon, "
            "so it stays open even after closing its windows.\n\n"
            "Quit it from 🎙️ → Quit, or quit it now and let this copy take over.",
            ok="Quit the other instance",
            cancel="OK",
        )
        if resp == 1:  # "Quit the other instance"
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
            rumps.alert(
                "Wisper Free",
                "Asked the other instance to quit. Open Wisper Free again to "
                "start fresh.",
            )
    else:
        # PID gone but lock still reported held (shouldn't happen with flock,
        # but be defensive): tell the user to retry.
        rumps.alert(
            "Wisper Free is already running",
            "Another instance (menu-bar or terminal) holds the hotkey. If you "
            "just quit it, wait a moment and reopen.",
        )


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


if __name__ == "__main__":
    main()
