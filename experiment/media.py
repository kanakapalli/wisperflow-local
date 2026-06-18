"""Pause the now-playing media while dictating, then resume it (macOS).

App-agnostic and prompt-free: uses Apple's private MediaRemote framework to send
Pause / Play to whichever app currently owns the system "Now Playing" slot —
Spotify, Apple Music, a browser playing video, etc. This is the same channel the
keyboard media keys use, so there are no per-app "control Spotify" Automation
prompts (which is why we don't drive players via AppleScript).

Only pause/resume when something is ACTUALLY playing:
  - ``MRMediaRemoteSendCommand(Pause)`` reports whether the command was *dispatched*,
    not whether anything was playing, so it "succeeds" even with nothing playing.
    Resuming after that would START audio the user never had going — bad UX.
  - We ask MediaRemote for the now-playing app's real play/pause state via
    ``MRMediaRemoteGetNowPlayingApplicationIsPlaying``. This is the authoritative
    signal, so a player that is *paused* (but still holding the audio device open)
    is correctly read as "not playing" and never resumed after dictation.
  - If that query is unavailable we fall back to CoreAudio's
    ``kAudioDevicePropertyDeviceIsRunningSomewhere`` on the default output device.
    That's coarser (a paused-but-open player reads as "running"), so it's only the
    fallback. We only Play on stop if we actually Paused (tracked per dictation).

Everything is best-effort and swallowed on error: if MediaRemote / CoreAudio is
unavailable the controller silently does nothing.
"""
from __future__ import annotations

import ctypes
from ctypes import (
    CFUNCTYPE, POINTER, byref, c_bool, c_int32, c_long, c_uint32, c_ulong,
    c_void_p, sizeof,
)
import threading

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


# --------------------------------------------- MediaRemote now-playing state
# MRMediaRemoteGetNowPlayingApplicationIsPlaying is async: it takes a dispatch
# queue and an Objective-C block invoked with a Boolean. ctypes can't make ObjC
# blocks natively, so we build a *global* block by hand (proper _NSConcreteGlobal
# Block isa — a malformed/stack block is what crashes here) and run it on a
# libdispatch global worker queue, then block on an Event so callers stay sync.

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


def _now_playing_is_playing(timeout: float = 0.5):
    """Whether the now-playing app is actively playing.

    Returns True/False, or None if MediaRemote couldn't answer (so the caller can
    fall back to the coarser CoreAudio check)."""
    fn = _load_isplaying()
    if not fn:
        return None
    result = {}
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


# ----------------------------------------------------------------- CoreAudio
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

    Pause only fires when audio is actually playing, and resume only fires if we
    successfully paused for this dictation — so an idle player (or a missing
    MediaRemote / CoreAudio) never spuriously starts playback.

    ``pause()`` is fast and synchronous and must be called BEFORE any of our own
    output cues play, otherwise the start cue would itself trip the
    "is audio playing?" check."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._paused = False

    def pause(self) -> None:
        with self._lock:
            if self._paused:
                return
            # Prefer MediaRemote's real play/pause state: a paused player can still
            # hold the output device "running", which CoreAudio reads as playing —
            # that's what made us resume already-paused music. Fall back to
            # CoreAudio only when MediaRemote can't answer.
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
