"""Permission checks + requests for onboarding.

macOS gates two things the app needs (handled here):
- Microphone: queried/requested via AVFoundation (shows the system prompt).
- Accessibility: queried via AXIsProcessTrusted; prompting opens the system
  dialog (and we also deep-link to the right Settings pane).

Windows / Linux have no equivalent per-app trust gate for global hotkeys or
keystroke injection, so on those platforms the checks below report "granted" and
the prompts are no-ops — onboarding sails past the permission steps. (Windows 10/11
does ask for microphone access on first capture, but that's the standard OS prompt
the recorder triggers itself.)

All functions are best-effort: if a framework isn't available they degrade to
"unknown" / opening System Settings, never raising.
"""
from __future__ import annotations

import subprocess
import sys

from backend import IS_MAC

# Our bundle id (see WisperFree.spec). TCC keys microphone/accessibility grants
# by this when running as the packaged app, so it's also what `tccutil reset`
# needs to clear a stuck decision.
BUNDLE_ID = "com.wisperfree.local"

# --- Microphone -------------------------------------------------------------
_AVF = None
try:  # pragma: no cover - platform dependent
    import AVFoundation as _AVF  # type: ignore
except Exception:
    _AVF = None

_MIC_STATUS = {0: "undetermined", 1: "restricted", 2: "denied", 3: "granted"}


def is_bundled() -> bool:
    """True when running as the packaged Wisper Free.app (vs. dev `python`)."""
    return bool(getattr(sys, "frozen", False))


def _run_on_main(fn) -> None:
    """Run ``fn`` on the main thread.

    The HTTP handler that calls into here runs on a background thread, but the
    AVFoundation consent prompt only presents reliably from the main thread (the
    one rumps runs its run loop on). Runs inline if we're already on the main
    thread; otherwise schedules ``fn`` on it (non-blocking — the request is
    async anyway). Falls back to calling inline if pyobjc isn't available."""
    try:
        from Foundation import NSThread  # type: ignore

        if NSThread.isMainThread():
            fn()
            return
        from PyObjCTools import AppHelper  # type: ignore

        AppHelper.callAfter(fn)
        return
    except Exception:
        pass
    fn()


def mic_status() -> str:
    if not IS_MAC:
        return "granted"  # no per-app mic gate to pre-check off macOS
    if _AVF is None:
        return "unknown"
    try:
        s = _AVF.AVCaptureDevice.authorizationStatusForMediaType_(_AVF.AVMediaTypeAudio)
        return _MIC_STATUS.get(int(s), "unknown")
    except Exception:
        return "unknown"


def request_mic() -> None:
    """Show the microphone permission prompt (async).

    The AVFoundation request is dispatched to the main thread — it's what
    presents the system consent dialog, and it only does so reliably on the
    main run-loop thread (the HTTP handler that calls this runs in a worker).

    Always also opens a brief PortAudio stream: that's what the live recorder
    does, and opening it makes CoreAudio enumerate audio devices — which is what
    triggers the macOS "find devices on your local network" prompt. Doing it here
    surfaces that prompt during onboarding instead of mid-dictation later."""
    if _AVF is not None:
        def _ask():  # runs on the main thread
            try:
                _AVF.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
                    _AVF.AVMediaTypeAudio, lambda granted: None
                )
            except Exception:
                pass
        _run_on_main(_ask)
    # Open a real input stream (also the TCC-prompt fallback when AVFoundation
    # isn't available). Best-effort: a denied mic just raises, which we swallow.
    try:
        import sounddevice as sd

        stream = sd.InputStream(channels=1, samplerate=16000)
        stream.start()
        stream.stop()
        stream.close()
    except Exception:
        pass


def reset_mic() -> bool:
    """Clear this app's microphone TCC decision so the prompt can show again.

    Once a microphone request has been denied, macOS never re-presents the
    consent dialog — and a stale decision (e.g. from an earlier build) can leave
    the app reporting "denied" with no working toggle in System Settings. This
    runs ``tccutil reset Microphone <bundle id>``, which the next ``request_mic``
    follows up with a fresh prompt. Best-effort; returns whether tccutil
    succeeded. Only meaningful for the packaged app (the bundle id only has a
    TCC record there)."""
    try:
        r = subprocess.run(
            ["tccutil", "reset", "Microphone", BUNDLE_ID],
            capture_output=True, text=True, timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


# --- Accessibility ----------------------------------------------------------
def accessibility_status() -> bool:
    if not IS_MAC:
        return True  # no Accessibility gate off macOS
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return False


def prompt_accessibility() -> bool:
    """Show the system 'grant Accessibility' dialog; returns current trust."""
    if not IS_MAC:
        return True
    try:
        from ApplicationServices import AXIsProcessTrustedWithOptions

        # kAXTrustedCheckOptionPrompt — the string the constant resolves to.
        return bool(AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True}))
    except Exception:
        return accessibility_status()


# --- Deep links to the right Settings panes ---------------------------------
def _open(url: str) -> None:
    try:
        subprocess.Popen(["open", url])
    except Exception:
        pass


def open_mic_settings() -> None:
    _open("x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone")


def open_accessibility_settings() -> None:
    _open("x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")


def status() -> dict:
    return {"mic": mic_status(), "accessibility": accessibility_status()}
