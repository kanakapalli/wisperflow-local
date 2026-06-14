"""System-wide text injection.

Pastes text into whatever app/text field currently has focus by putting the
text on the clipboard and simulating Cmd+V. Pasting (rather than synthesising
each character) is what makes this land reliably in any field across any app.

Two ways to fire Cmd+V are tried, in order:
  1. AppleScript via `osascript` driving System Events — the most reliable
     system-wide keystroke on macOS.
  2. pynput's Controller — fallback if osascript is unavailable/blocked.

Both require macOS **Accessibility** permission for the app launching Python
(Terminal / iTerm / VS Code). Without it the keystroke is silently dropped, so
we detect that up front and, instead of clobbering it, LEAVE the transcript on
the clipboard so you can paste manually with Cmd+V.
"""
from __future__ import annotations

import subprocess
import time

import pyperclip
from pynput.keyboard import Controller, Key

_kbd = Controller()

# AppleScript that sends Cmd+V to the frontmost app via the Accessibility API.
_PASTE_OSA = 'tell application "System Events" to keystroke "v" using command down'

_HINT = (
    "[inject] Couldn't auto-paste — this process lacks Accessibility "
    "permission.\n"
    "         Your transcript is on the clipboard: press Cmd+V to paste it.\n"
    "         Fix auto-paste: System Settings → Privacy & Security → "
    "Accessibility →\n"
    "         enable the app running this (Terminal / iTerm / VS Code), then "
    "FULLY quit\n"
    "         and reopen it."
)


def is_trusted() -> bool | None:
    """True/False if this process has macOS Accessibility trust, or None if it
    can't be determined (pyobjc not available)."""
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return None


def _paste_via_osascript() -> bool:
    """Fire Cmd+V through System Events. Returns True on a clean exit."""
    try:
        result = subprocess.run(
            ["osascript", "-e", _PASTE_OSA],
            capture_output=True,
            timeout=3,
        )
        return result.returncode == 0
    except Exception:
        return False


def _paste_via_pynput() -> None:
    """Fire Cmd+V through pynput (best effort; can't confirm success)."""
    try:
        with _kbd.pressed(Key.cmd):
            _kbd.press("v")
            _kbd.release("v")
    except Exception:
        pass


def paste_text(text: str, restore_clipboard: bool = True) -> None:
    """Paste `text` into the currently focused text field, anywhere in macOS.

    If we don't have Accessibility permission (so the keystroke would be
    dropped), the transcript is left on the clipboard for manual Cmd+V instead
    of being overwritten by the clipboard-restore.
    """
    if not text:
        return

    trusted = is_trusted()
    if trusted is False:
        # Auto-paste will not work. Put the text on the clipboard and stop —
        # do NOT restore, so a manual Cmd+V actually pastes the transcript.
        pyperclip.copy(text)
        print(_HINT, flush=True)
        return

    previous = ""
    if restore_clipboard:
        try:
            previous = pyperclip.paste()
        except Exception:
            previous = ""

    pyperclip.copy(text)
    time.sleep(0.05)  # let the clipboard settle before pasting

    pasted = _paste_via_osascript()
    if not pasted:
        _paste_via_pynput()

    # Only restore the old clipboard if we actually managed to paste; otherwise
    # keep the transcript available for a manual Cmd+V.
    if pasted and restore_clipboard:
        time.sleep(0.25)
        try:
            pyperclip.copy(previous)
        except Exception:
            pass
    elif not pasted:
        print(
            "[inject] Paste keystroke may not have registered — transcript is "
            "on the clipboard; press Cmd+V if it didn't appear.",
            flush=True,
        )
