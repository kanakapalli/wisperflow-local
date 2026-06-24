"""Wisper Free system-tray app for Windows / Linux (pystray equivalent of the
macOS ``menu_app``).

A 🎙️ icon lives in the system tray. Right-click drops down:

    Status: …            (live engine state, non-clickable)
    Model ▸              (radio list — switch the active Whisper model)
    ─────
    Dashboard / Settings / Setup Guide…   (open the local web UI)
    ─────
    Logout / Quit

The record → transcribe → cleanup → paste pipeline is the SAME
``engine.DictationEngine`` the macOS app uses; only the tray shell differs. The
tray icon colour + tooltip track the engine state via a small poller thread.

Run:  python -m menubar            (the package dispatcher picks this off macOS)
"""
from __future__ import annotations

import sys
import threading
import time
import webbrowser
from pathlib import Path

# Make the original modules (../experiment) + this folder importable, menubar
# first so its cross-platform shims shadow the experiment originals.
_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent / "experiment"), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pyperclip
import pystray
from PIL import Image, ImageDraw
from pystray import Menu, MenuItem

import history
import singleinstance
from backend import IS_WINDOWS
from model_picker import MODELS, resolve_repo
from state import load_state, save_state

import server
from engine import (
    ERROR,
    IDLE,
    LOADING,
    RECORDING,
    TRANSCRIBING,
    DictationEngine,
)

# Tray icon colour + tooltip per engine state.
_STATE_COLOR = {
    IDLE: (52, 152, 219),         # blue — ready
    LOADING: (241, 196, 15),      # yellow — loading model
    RECORDING: (231, 76, 60),     # red — recording
    TRANSCRIBING: (230, 126, 34), # orange — transcribing
    ERROR: (149, 165, 166),       # grey — error
}
_STATUS_LABEL = {
    IDLE: "Ready — hold your hotkey to talk",
    LOADING: "Loading model…",
    RECORDING: "Recording…",
    TRANSCRIBING: "Transcribing…",
    ERROR: "Error (see Settings)",
}


def _icon_image(state: str) -> Image.Image:
    """A simple filled-circle tray glyph coloured by engine state."""
    color = _STATE_COLOR.get(state, _STATE_COLOR[IDLE])
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((8, 8, 56, 56), fill=color)
    # A little white "mic" bar so it reads as more than a dot.
    d.rounded_rectangle((28, 18, 36, 38), radius=4, fill=(255, 255, 255, 235))
    d.line((32, 40, 32, 46), fill=(255, 255, 255, 235), width=3)
    return img


def _confirm(title: str, message: str) -> bool:
    """Best-effort yes/no dialog. MessageBox on Windows; otherwise assume yes."""
    if IS_WINDOWS:
        try:
            import ctypes

            MB_OKCANCEL = 0x1
            IDOK = 1
            return ctypes.windll.user32.MessageBoxW(0, message, title, MB_OKCANCEL) == IDOK
        except Exception:
            return True
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        ok = messagebox.askokcancel(title, message)
        root.destroy()
        return bool(ok)
    except Exception:
        return True


def _notify(title: str, message: str) -> None:
    if IS_WINDOWS:
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, title, 0x40)  # MB_ICONINFORMATION
            return
        except Exception:
            pass
    print(f"{title}: {message}", flush=True)


class WisperFreeTray:
    def __init__(self):
        self._url = server.start()

        self.engine = DictationEngine()
        server._Ctx.engine = self.engine  # let Settings POST apply live

        self._selected_repo = resolve_repo(
            load_state().get("model", MODELS[0]["repo"] if MODELS else "")
        )
        self._last_state = None

        self.icon = pystray.Icon(
            "wisperfree",
            icon=_icon_image(IDLE),
            title="Wisper Free — starting…",
            menu=self._build_menu(),
        )

        if load_state().get("onboarded"):
            self.engine.start()
        else:
            # First launch: onboard in the browser; engine starts (with the chosen
            # model) when onboarding completes (server.py), as on macOS.
            webbrowser.open(f"{self._url}/onboarding")

    # ------------------------------------------------------------------- menu
    def _build_menu(self) -> Menu:
        model_items = [
            MenuItem(
                f'{m["label"]}  ({m["size"]})',
                self._make_pick(m["repo"]),
                checked=self._make_checked(m["repo"]),
                radio=True,
            )
            for m in MODELS
        ]
        return Menu(
            MenuItem(lambda item: self._status_text(), None, enabled=False),
            Menu.SEPARATOR,
            MenuItem("Model", Menu(*model_items)),
            Menu.SEPARATOR,
            MenuItem("Copy Last Transcript", self._copy_last_transcript),
            MenuItem("Dashboard", lambda i: webbrowser.open(f"{self._url}/dashboard")),
            MenuItem("Settings", lambda i: webbrowser.open(f"{self._url}/settings")),
            MenuItem("Setup Guide…", lambda i: webbrowser.open(f"{self._url}/onboarding")),
            Menu.SEPARATOR,
            MenuItem("Logout", self._logout),
            MenuItem("Quit", self._quit),
        )

    def _status_text(self) -> str:
        state = self.engine.state
        if state == ERROR and self.engine.last_error:
            return f"Error: {self.engine.last_error[:40]}"
        return _STATUS_LABEL.get(state, "")

    def _make_pick(self, repo: str):
        def _action(icon, item):
            self._selected_repo = repo
            save_state(model=repo)
            self.engine.set_model(repo)
            self.icon.update_menu()
        return _action

    def _make_checked(self, repo: str):
        return lambda item: self._selected_repo == repo

    # --------------------------------------------------------------- handlers
    def _copy_last_transcript(self, icon, item):
        """Put the most recent transcript back on the clipboard for a manual paste."""
        entries = history.all_entries(newest_first=True)
        text = entries[0]["text"] if entries else ""
        if not text:
            _notify("Wisper Free", "No transcripts yet.")
            return
        try:
            pyperclip.copy(text)
        except Exception as exc:
            _notify("Wisper Free", f"Couldn't copy: {exc}")
            return
        preview = text if len(text) <= 60 else text[:57] + "…"
        _notify("Wisper Free", f"Copied last transcript:\n{preview}")

    def _logout(self, icon, item):
        if not _confirm(
            "Sign out",
            "Accounts/cloud sync aren't enabled in this local build.\n"
            "Sign out clears your saved preferences (model, hotkey, settings). "
            "Your transcript history is kept.\n\nProceed?",
        ):
            return
        try:
            from state import STATE_PATH
            import os

            if os.path.exists(STATE_PATH):
                os.remove(STATE_PATH)
        except Exception:
            pass

    def _quit(self, icon, item):
        try:
            self.engine.stop()
        except Exception:
            pass
        singleinstance.release()
        self.icon.stop()

    # ------------------------------------------------------------------- run
    def _poll(self):
        """Reflect engine state into the tray icon colour + tooltip."""
        while True:
            state = self.engine.state
            if state != self._last_state:
                self._last_state = state
                try:
                    self.icon.icon = _icon_image(state)
                    self.icon.title = f"Wisper Free — {_STATUS_LABEL.get(state, '')}"
                    self.icon.update_menu()
                except Exception:
                    pass
            time.sleep(0.4)

    def run(self):
        threading.Thread(target=self._poll, daemon=True).start()
        self.icon.run()  # blocks on the main thread


def main():
    if not singleinstance.acquire():
        pid = singleinstance.holder_pid()
        if pid is not None and singleinstance.pid_alive(pid):
            _notify(
                "Wisper Free is already running",
                "It lives in the system tray (the 🎙️ icon near the clock). "
                "Quit it from there (right-click → Quit) before starting a new copy.",
            )
        else:
            _notify(
                "Wisper Free is already running",
                "Another instance holds the hotkey. If you just quit it, wait a "
                "moment and reopen.",
            )
        return
    WisperFreeTray().run()


if __name__ == "__main__":
    main()
