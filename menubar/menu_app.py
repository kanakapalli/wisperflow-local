"""Wisper Free menu-bar app (Tier 1).

A 🎙️ icon lives in the macOS menu bar. Clicking it drops down:

    Status: …                (live engine state)
    Model ▸                  (toggle which Whisper model is active)
    ─────
    Dashboard                (opens the transcript-history screen in the browser)
    Settings                 (opens the settings screen in the browser)
    ─────
    Logout                   (sign out / reset local preferences)
    Quit

The heavy lifting (record → transcribe → cleanup → paste) is done by
``menubar.engine.DictationEngine``, which reuses the original project modules.
Nothing in the existing CLI app is modified.

Run:  python -m menubar.menu_app
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

import rumps

# Make both the project root (config, state, …) and this folder (server,
# engine, …) importable, whether run via `python -m menubar.menu_app`,
# `python menubar/menu_app.py`, or from a PyInstaller bundle.
_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from model_picker import MODELS, resolve_repo  # noqa: E402
from state import load_state, save_state  # noqa: E402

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


def _notify(title, subtitle, message):
    """rumps.notification, but safe when run from the interpreter (un-bundled),
    where the Notification Center API can raise for lack of a bundle id."""
    try:
        rumps.notification(title, subtitle, message, sound=False)
    except Exception:
        pass


def _acquire_single_instance_lock():
    """Hold a lock so the menu-bar app and the CLI app can't both grab the
    global hotkey at once (they'd fight over recording/paste)."""
    os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
    f = open(_LOCK_PATH, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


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
            rumps.MenuItem("Dashboard", callback=self._open_dashboard),
            rumps.MenuItem("Settings", callback=self._open_settings),
            rumps.MenuItem("Setup Guide…", callback=self._open_onboarding),
            None,
            rumps.MenuItem("Logout", callback=self._logout),
            rumps.MenuItem("Quit", callback=self._quit),
        ]

        self.engine = DictationEngine()
        server._Ctx.engine = self.engine  # let Settings POST apply live

        # macOS only re-evaluates Accessibility trust for the global-hotkey event
        # tap when the process (re)launches. So if we start up untrusted, watch
        # for the grant and relaunch ourselves the moment it lands — otherwise
        # the hotkey stays dead until the user manually quits & reopens.
        self._was_trusted = self.engine.trusted() is True
        self._relaunching = False

        if load_state().get("onboarded"):
            # Returning user: start the engine now (loads the model, grabs the
            # hotkey).
            self.engine.start()
            self._maybe_warn_accessibility()
        else:
            # First launch: run onboarding. The engine is started — with the
            # model the user picks there — once onboarding finishes (server.py),
            # so we don't download the default model before they've chosen.
            webbrowser.open(f"{self._url}/onboarding")

        # Fire a one-shot "ready" notification the first time the engine loads.
        self._ready_announced = False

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

        # Announce readiness once the model has finished loading.
        if not self._ready_announced and self.engine.ready and state == IDLE:
            self._ready_announced = True
            self._announce_ready()

    def _announce_ready(self):
        key = self.engine.hotkey_name
        if self.engine.trusted() is False:
            # The hotkey listener won't get events until Accessibility is active,
            # which requires a relaunch after the grant — say so explicitly.
            _notify(
                "Wisper Free loaded — one more step",
                "Quit & reopen for the hotkey to work",
                "Accessibility must be active for the global hotkey. Quit "
                "Wisper Free (🎙️ → Quit) and reopen it once.",
            )
        else:
            _notify(
                "Wisper Free is ready",
                f"Hold {key} to talk",
                "Hold your hotkey anywhere, speak, then release — your words "
                "paste into the focused app.",
            )

    # --------------------------------------------------------------- handlers
    def _on_pick_model(self, sender):
        for repo, item in self._model_items.items():
            item.state = 1 if item is sender else 0
        save_state(model=sender.repo)
        self.engine.set_model(sender.repo)
        _notify("Wisper Free", "Model switched",
                f"Now using {sender.repo.split('/')[-1]}")

    def _open_dashboard(self, _):
        webbrowser.open(f"{self._url}/dashboard")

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
            _notify("Wisper Free", "Signed out",
                    "Preferences reset to defaults.")

    def _quit(self, _):
        try:
            self.engine.stop()
        except Exception:
            pass
        rumps.quit_application()

    # ----------------------------------------------------------- permissions
    def _check_accessibility_grant(self):
        """If we started untrusted and the user has now granted Accessibility,
        relaunch so the global-hotkey event tap picks it up."""
        if self._was_trusted or self._relaunching:
            return
        if self.engine.trusted() is not True:
            return
        # Only auto-relaunch once the engine is live (don't yank the app out from
        # under someone mid-onboarding). Mark trusted so we never loop on it.
        self._was_trusted = True
        if not getattr(self.engine, "started", False):
            return
        self._relaunch_for_accessibility()

    def _relaunch_for_accessibility(self):
        app = _app_bundle_path()
        if app is None:
            # Dev run (not a .app bundle): can't relaunch ourselves cleanly, so
            # just tell the user to do it once.
            _notify(
                "Wisper Free — finish setup",
                "Quit & reopen for the hotkey to work",
                "Accessibility is granted. Quit Wisper Free (🎙️ → Quit) and "
                "reopen it once so the global hotkey takes effect.",
            )
            return
        self._relaunching = True
        _notify(
            "Wisper Free is reopening",
            "Activating your hotkey",
            "Accessibility granted — restarting once so the global hotkey "
            "works.",
        )
        # Reopen after this process dies (which frees the single-instance lock).
        subprocess.Popen(["/bin/sh", "-c", f'sleep 1; open "{app}"'])
        self._quit(None)

    def _maybe_warn_accessibility(self):
        trusted = self.engine.trusted()
        if trusted is False:
            _notify(
                "Wisper Free needs Accessibility",
                "Enable it for the global hotkey & auto-paste",
                "System Settings → Privacy & Security → Accessibility → enable "
                "this app, then quit & reopen.",
            )


def main():
    lock = _acquire_single_instance_lock()
    if lock is None:
        rumps.alert(
            "Wisper Free is already running",
            "Another instance (menu-bar or terminal) already holds the hotkey.",
        )
        return
    WisperFreeApp().run()


if __name__ == "__main__":
    main()
