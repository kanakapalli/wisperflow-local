"""macOS permission checks + requests for onboarding.

- Microphone: queried/requested via AVFoundation (shows the system prompt).
- Accessibility: queried via AXIsProcessTrusted; prompting opens the system
  dialog (and we also deep-link to the right Settings pane).

All functions are best-effort: if a framework isn't available they degrade to
"unknown" / opening System Settings, never raising.
"""
from __future__ import annotations

import subprocess

# --- Microphone -------------------------------------------------------------
_AVF = None
try:  # pragma: no cover - platform dependent
    import AVFoundation as _AVF  # type: ignore
except Exception:
    _AVF = None

_MIC_STATUS = {0: "undetermined", 1: "restricted", 2: "denied", 3: "granted"}


def mic_status() -> str:
    if _AVF is None:
        return "unknown"
    try:
        s = _AVF.AVCaptureDevice.authorizationStatusForMediaType_(_AVF.AVMediaTypeAudio)
        return _MIC_STATUS.get(int(s), "unknown")
    except Exception:
        return "unknown"


def request_mic() -> None:
    """Show the microphone permission prompt (async)."""
    if _AVF is not None:
        try:
            _AVF.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
                _AVF.AVMediaTypeAudio, lambda granted: None
            )
            return
        except Exception:
            pass
    # Fallback: opening a mic stream triggers the TCC prompt in a bundled app.
    try:
        import sounddevice as sd

        stream = sd.InputStream(channels=1, samplerate=16000)
        stream.start()
        stream.stop()
        stream.close()
    except Exception:
        pass


# --- Accessibility ----------------------------------------------------------
def accessibility_status() -> bool:
    try:
        from ApplicationServices import AXIsProcessTrusted

        return bool(AXIsProcessTrusted())
    except Exception:
        return False


def prompt_accessibility() -> bool:
    """Show the system 'grant Accessibility' dialog; returns current trust."""
    try:
        from ApplicationServices import AXIsProcessTrustedWithOptions

        # kAXTrustedCheckOptionPrompt — the string the constant resolves to.
        return bool(AXIsProcessTrustedWithOptions({"AXTrustedCheckOptionPrompt": True}))
    except Exception:
        return accessibility_status()


# --- Notifications ----------------------------------------------------------
def test_notification() -> None:
    """Fire a test notification, which also triggers the system's
    'allow notifications' prompt the first time.

    In the bundled app ``rumps.notification`` posts as Wisper Free (and prompts
    for its own notification permission). Un-bundled (dev), that API can raise
    for lack of a bundle id, so fall back to ``osascript``."""
    try:
        import rumps  # noqa: WPS433 - optional/heavy, import lazily

        rumps.notification(
            "Wisper Free", "Notifications are working",
            "You'll see alerts like this for model switches and errors.",
            sound=True,
        )
        return
    except Exception:
        pass
    try:
        subprocess.Popen([
            "osascript", "-e",
            'display notification "You\'ll see alerts like this." '
            'with title "Wisper Free" sound name "Glass"',
        ])
    except Exception:
        pass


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


def open_notification_settings() -> None:
    _open("x-apple.systempreferences:com.apple.preference.notifications")


def status() -> dict:
    return {"mic": mic_status(), "accessibility": accessibility_status()}
