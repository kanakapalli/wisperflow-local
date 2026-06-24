"""Pause now-playing media while dictating, then resume it.

On macOS we tap the system **Play/Pause media key** (the one on F8) — the exact
key you can press by hand to pause/resume Spotify, Apple Music, a browser video,
etc. It's the same channel the hardware keys use (so no per-app Automation
prompts) and, unlike Apple's private MediaRemote block API we used before, it has
no ctypes/Objective-C block lifetime to get wrong (that mismatch was crashing the
app with a SIGSEGV after a few uses).

The media key is a *toggle*, so to avoid STARTING audio that wasn't playing we
only tap it when something is actually playing, detected via CoreAudio's "is the
default output actually running?" check. We tap once to pause and again to
resume, and only resume if we actually paused this dictation. On other platforms
there's no equivalent prompt-free, app-agnostic control, so :class:`MediaController`
is a safe no-op.

Everything is best-effort and swallowed on error.
"""
from __future__ import annotations

import threading

from backend import IS_MAC

if IS_MAC:
    import ctypes
    from ctypes import POINTER, byref, c_int32, c_uint32, sizeof

    from pynput.keyboard import Controller as _KbController, Key as _KbKey

    _CA_PATH = "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"

    # --- play/pause media key ----------------------------------------------
    # pynput synthesises the system-defined media-key event (NX_KEYTYPE_PLAY),
    # i.e. exactly what pressing F8 does. One controller for the process; tapping
    # it is the whole pause/resume mechanism now.
    _kb = _KbController()
    _kb_lock = threading.Lock()

    def _tap_play_pause() -> bool:
        """Tap the Play/Pause media key. True if the tap was dispatched."""
        try:
            with _kb_lock:
                _kb.tap(_KbKey.media_play_pause)
            return True
        except Exception:
            return False

    # --- CoreAudio "is the output running?" --------------------------------
    class _AudioObjectPropertyAddress(ctypes.Structure):
        _fields_ = [
            ("mSelector", c_uint32),
            ("mScope", c_uint32),
            ("mElement", c_uint32),
        ]

    def _fourcc(s: str) -> int:
        return (ord(s[0]) << 24) | (ord(s[1]) << 16) | (ord(s[2]) << 8) | ord(s[3])

    _K_SYSTEM_OBJECT = 1
    _SEL_DEFAULT_OUTPUT = _fourcc("dOut")  # kAudioHardwarePropertyDefaultOutputDevice
    _SEL_RUNNING_SOMEWHERE = _fourcc("gone")  # kAudioDevicePropertyDeviceIsRunningSomewhere
    _SCOPE_GLOBAL = _fourcc("glob")  # kAudioObjectPropertyScopeGlobal
    _ELEMENT_MAIN = 0  # kAudioObjectPropertyElementMain

    _ca = None
    _ca_lock = threading.Lock()

    def _coreaudio():
        global _ca
        with _ca_lock:
            if _ca is None:
                try:
                    ca = ctypes.CDLL(_CA_PATH)
                    ca.AudioObjectGetPropertyData.restype = c_int32  # OSStatus
                    ca.AudioObjectGetPropertyData.argtypes = [
                        c_uint32,
                        POINTER(_AudioObjectPropertyAddress),
                        c_uint32,
                        ctypes.c_void_p,
                        POINTER(c_uint32),
                        ctypes.c_void_p,
                    ]
                    _ca = ca
                except Exception:
                    _ca = False
            return _ca or None

    def _get_uint32(obj_id: int, selector: int) -> int | None:
        ca = _coreaudio()
        if not ca:
            return None
        try:
            addr = _AudioObjectPropertyAddress(selector, _SCOPE_GLOBAL, _ELEMENT_MAIN)
            out = c_uint32(0)
            size = c_uint32(sizeof(out))
            status = ca.AudioObjectGetPropertyData(
                obj_id, byref(addr), 0, None, byref(size), byref(out)
            )
            if status != 0:
                return None
            return out.value
        except Exception:
            return None

    def _is_audio_playing() -> bool:
        """True if the default output device currently has running audio IO."""
        dev = _get_uint32(_K_SYSTEM_OBJECT, _SEL_DEFAULT_OUTPUT)
        if not dev:
            return False
        running = _get_uint32(dev, _SEL_RUNNING_SOMEWHERE)
        return bool(running)

    class MediaController:
        """Pauses now-playing media on ``pause()`` and resumes on ``resume()``
        by tapping the system Play/Pause media key.

        Pause only fires when audio is actually playing, and resume only if we
        paused this dictation. ``pause()`` is synchronous and must run BEFORE our
        own start cue (the cue would itself read as playing under CoreAudio)."""

        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._paused = False

        def pause(self) -> None:
            with self._lock:
                if self._paused:
                    return
                # The media key is a toggle, so only tap it when something is
                # really playing — otherwise we'd START audio that wasn't going.
                if not _is_audio_playing():
                    return
                self._paused = _tap_play_pause()

        def resume(self) -> None:
            with self._lock:
                if not self._paused:
                    return
                self._paused = False
            _tap_play_pause()

else:

    class MediaController:
        """No-op media controller for non-macOS platforms.

        Pausing system playback prompt-free and app-agnostically isn't available
        outside macOS, so dictation simply records over any playing audio."""

        def pause(self) -> None:  # noqa: D401 - trivial
            pass

        def resume(self) -> None:
            pass
