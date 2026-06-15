"""System-wide text injection (cross-platform).

Pastes text into whatever field has focus by putting it on the clipboard and
simulating the paste shortcut. Pasting (rather than typing each character) is
what makes it land reliably across any app.

  - macOS:   Cmd+V via AppleScript (``osascript`` → System Events), with a
             pynput fallback. Requires **Accessibility** permission; without it
             the keystroke is silently dropped, so we detect that and instead
             LEAVE the transcript on the clipboard for a manual Cmd+V.
  - Windows / Linux: Ctrl+V via pynput. There's no per-app trust gate, so
             ``is_trusted()`` returns True and auto-paste just works.
"""
from __future__ import annotations

import subprocess
import time

import pyperclip
from pynput.keyboard import Controller, Key

from backend import IS_MAC

_kbd = Controller()

# The platform paste modifier: Cmd on macOS, Ctrl elsewhere.
_PASTE_MOD = Key.cmd if IS_MAC else Key.ctrl

# AppleScript that sends Cmd+V to the frontmost app via the Accessibility API.
_PASTE_OSA = 'tell application "System Events" to keystroke "v" using command down'

_HINT = (
    "[inject] Couldn't auto-paste — this process lacks Accessibility "
    "permission.\n"
    "         Your transcript is on the clipboard: press Cmd+V to paste it.\n"
    "         Fix auto-paste: System Settings → Privacy & Security → "
    "Accessibility →\n"
    "         enable the app running this, then FULLY quit and reopen it."
)


def is_trusted() -> bool | None:
    """True/False if this process may inject keystrokes, or None if unknown.

    Only macOS gates this (Accessibility). On Windows/Linux there's no such
    grant, so we report True."""
    if not IS_MAC:
        return True
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return None


def _paste_via_osascript() -> bool:
    """macOS: fire Cmd+V through System Events. True on a clean exit."""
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
    """Fire the paste shortcut through pynput (best effort)."""
    try:
        with _kbd.pressed(_PASTE_MOD):
            _kbd.press("v")
            _kbd.release("v")
    except Exception:
        pass


def paste_text(text: str, restore_clipboard: bool = True) -> None:
    """Paste ``text`` into the currently focused text field.

    On macOS without Accessibility permission the transcript is left on the
    clipboard for a manual Cmd+V instead of being overwritten by the restore."""
    if not text:
        return

    trusted = is_trusted()
    if trusted is False:
        # Auto-paste won't work. Leave the text on the clipboard; do NOT restore.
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

    # On macOS the osascript route is the most reliable; elsewhere pynput is it.
    pasted = _paste_via_osascript() if IS_MAC else False
    if not pasted:
        _paste_via_pynput()
        # Outside macOS we can't confirm the keystroke, but there's no trust gate
        # so assume it landed and proceed to restore the clipboard.
        pasted = pasted or not IS_MAC

    if pasted and restore_clipboard:
        time.sleep(0.25)
        try:
            pyperclip.copy(previous)
        except Exception:
            pass
    elif not pasted:
        print(
            "[inject] Paste keystroke may not have registered — transcript is "
            "on the clipboard; press the paste shortcut if it didn't appear.",
            flush=True,
        )
