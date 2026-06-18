"""Pause now-playing media while dictating, then resume it.

macOS uses Apple's private MediaRemote framework (the same channel as the
keyboard media keys, so no per-app Automation prompts). We gate pausing on
MediaRemote's own now-playing playback state, so a player that is *paused* (but
still holding the audio device open) is never spuriously started after
dictation. If that query is unavailable we fall back to CoreAudio's "is the
default output actually running?" check. On other platforms there's no
equivalent prompt-free, app-agnostic control, so :class:`MediaController` is a
safe no-op.

Everything is best-effort and swallowed on error.
"""
from __future__ import annotations

import threading

from backend import IS_MAC

if IS_MAC:
    import ctypes
    from ctypes import (
        CFUNCTYPE,
        POINTER,
        byref,
        c_bool,
        c_int32,
        c_long,
        c_uint32,
        c_ulong,
        c_void_p,
        sizeof,
    )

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

    # --- MediaRemote now-playing state --------------------------------------
    # MRMediaRemoteGetNowPlayingApplicationIsPlaying is async: it takes a
    # dispatch queue and an Objective-C block invoked with a Boolean. We build a
    # global block by hand (ctypes can't make ObjC blocks natively) and run it on
    # a libdispatch global worker queue, then block on an Event so callers stay
    # synchronous. This reports the actual play/pause state, unlike CoreAudio's
    # device-running proxy which reads paused-but-open players as "playing".

    _libsys = ctypes.CDLL(None)
    _BLOCK_INVOKE = CFUNCTYPE(None, c_void_p, c_bool)

    class _BlockDescriptor(ctypes.Structure):
        _fields_ = [("reserved", c_ulong), ("size", c_ulong)]

    class _Block(ctypes.Structure):
        _fields_ = [
            ("isa", c_void_p),
            ("flags", c_int32),
            ("reserved", c_int32),
            ("invoke", _BLOCK_INVOKE),
            ("descriptor", POINTER(_BlockDescriptor)),
        ]

    _BLOCK_IS_GLOBAL = 1 << 28

    _mr_isplaying = None
    _mr_isplaying_lock = threading.Lock()

    def _load_isplaying():
        global _mr_isplaying
        with _mr_isplaying_lock:
            if _mr_isplaying is None:
                lib = _load()
                try:
                    fn = lib.MRMediaRemoteGetNowPlayingApplicationIsPlaying
                    fn.argtypes = [c_void_p, c_void_p]
                    fn.restype = None
                    _libsys.dispatch_get_global_queue.argtypes = [c_long, c_ulong]
                    _libsys.dispatch_get_global_queue.restype = c_void_p
                    _mr_isplaying = fn
                except Exception:
                    _mr_isplaying = False  # tried and failed
            return _mr_isplaying or None

    def _now_playing_is_playing(timeout: float = 0.5) -> bool | None:
        """Whether the now-playing app is actively playing.

        Returns True/False, or None if MediaRemote couldn't answer (so the
        caller can fall back to a coarser check)."""
        fn = _load_isplaying()
        if not fn:
            return None
        result: dict[str, bool] = {}
        done = threading.Event()

        def _cb(_block, playing):
            result["v"] = bool(playing)
            done.set()

        # Keep every piece referenced until the block has fired.
        invoke = _BLOCK_INVOKE(_cb)
        desc = _BlockDescriptor(0, sizeof(_Block))
        block = _Block()
        block.isa = ctypes.addressof(c_void_p.in_dll(_libsys, "_NSConcreteGlobalBlock"))
        block.flags = _BLOCK_IS_GLOBAL
        block.reserved = 0
        block.invoke = invoke
        block.descriptor = ctypes.pointer(desc)
        try:
            queue = _libsys.dispatch_get_global_queue(0, 0)
            fn(queue, byref(block))
        except Exception:
            return None
        if not done.wait(timeout):
            return None
        return result.get("v")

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

        Pause only fires when media is actually playing (per MediaRemote), and
        resume only if we successfully paused this dictation. ``pause()`` is
        synchronous and must run BEFORE our own start cue (the cue would itself
        read as playing under the CoreAudio fallback)."""

        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._paused = False

        def pause(self) -> None:
            with self._lock:
                if self._paused:
                    return
                # Prefer MediaRemote's real play/pause state: a paused player can
                # still hold the output device "running", which CoreAudio reads as
                # playing — that's what made us resume already-paused music. Only
                # fall back to CoreAudio when MediaRemote can't answer.
                playing = _now_playing_is_playing()
                if playing is None:
                    playing = _is_audio_playing()
                if not playing:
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
