"""Pause now-playing media while dictating, then resume it.

macOS uses Apple's private MediaRemote framework (the same channel as the
keyboard media keys, so no per-app Automation prompts), gated by CoreAudio's
"is the default output actually running?" check so an idle player never gets
spuriously started. On other platforms there's no equivalent prompt-free,
app-agnostic control, so :class:`MediaController` is a safe no-op.

Everything is best-effort and swallowed on error.
"""
from __future__ import annotations

import threading

from backend import IS_MAC

if IS_MAC:
    import ctypes
    from ctypes import POINTER, byref, c_uint32, c_int32, c_void_p, sizeof

    _MR_PATH = "/System/Library/PrivateFrameworks/MediaRemote.framework/MediaRemote"
    _CA_PATH = "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"

    # MediaRemote command ids (MRMediaRemoteCommand).
    _CMD_PLAY = 0
    _CMD_PAUSE = 1

    _lib = None
    _lib_lock = threading.Lock()

    def _load():
        """Load MediaRemote once. Returns the CDLL or None if unavailable."""
        global _lib
        with _lib_lock:
            if _lib is None:
                try:
                    lib = ctypes.CDLL(_MR_PATH)
                    lib.MRMediaRemoteSendCommand.argtypes = [ctypes.c_int, ctypes.c_void_p]
                    lib.MRMediaRemoteSendCommand.restype = ctypes.c_bool
                    _lib = lib
                except Exception:
                    _lib = False  # sentinel: tried and failed
            return _lib or None

    def _send(cmd: int) -> bool:
        lib = _load()
        if not lib:
            return False
        try:
            return bool(lib.MRMediaRemoteSendCommand(cmd, None))
        except Exception:
            return False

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
                        c_void_p,
                        POINTER(c_uint32),
                        c_void_p,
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
        """Pauses now-playing media on ``pause()`` and resumes on ``resume()``.

        Pause only fires when audio is actually playing, and resume only if we
        successfully paused this dictation. ``pause()`` is fast/synchronous and
        must run BEFORE our own start cue (the cue would itself read as playing)."""

        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._paused = False

        def pause(self) -> None:
            with self._lock:
                if self._paused:
                    return
                if not _is_audio_playing():
                    return
                self._paused = _send(_CMD_PAUSE)

        def resume(self) -> None:
            with self._lock:
                if not self._paused:
                    return
                self._paused = False
            _send(_CMD_PLAY)

else:

    class MediaController:
        """No-op media controller for non-macOS platforms.

        Pausing system playback prompt-free and app-agnostically isn't available
        outside macOS, so dictation simply records over any playing audio."""

        def pause(self) -> None:  # noqa: D401 - trivial
            pass

        def resume(self) -> None:
            pass
