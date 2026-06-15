"""Cross-platform single-instance guard for the tray/menu-bar app.

Only one copy may hold the global hotkey at a time; otherwise the instances fight
over recording/paste. This mirrors the lock the macOS menu-bar app used (an
``flock``'d PID file) and adds a Windows path (a named kernel mutex, plus the
same PID file so a second launch can still identify the holder).

  acquire()    -> True if we got the lock (and now hold it for the process life)
  release()    -> drop it (idempotent; also runs at exit)
  holder_pid() -> PID recorded by the current holder, or None
  pid_alive()  -> whether a PID is a live process
"""
from __future__ import annotations

import atexit
import os

from backend import IS_WINDOWS

_LOCK_PATH = os.path.join(
    os.path.expanduser("~"), ".config", "wisper-free", "app.lock"
)

# Kept process-global so the lock lives for the whole run and exit hooks can free it.
_lock_file = None      # POSIX: the flock'd file object
_win_mutex = None      # Windows: the named-mutex handle


def _write_pid() -> None:
    try:
        os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
        with open(_LOCK_PATH, "w") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass


# --- POSIX (fcntl flock) ----------------------------------------------------
def _acquire_posix() -> bool:
    global _lock_file
    import fcntl

    os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
    f = open(_LOCK_PATH, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    _lock_file = f
    return True


def _release_posix() -> None:
    global _lock_file
    if _lock_file is None:
        return
    import fcntl

    try:
        _lock_file.seek(0)
        _lock_file.truncate()
        fcntl.flock(_lock_file, fcntl.LOCK_UN)
        _lock_file.close()
    except Exception:
        pass
    _lock_file = None


# --- Windows (named mutex) --------------------------------------------------
_WIN_MUTEX_NAME = "Global\\WisperFreeSingleInstance"
_ERROR_ALREADY_EXISTS = 183


def _acquire_windows() -> bool:
    global _win_mutex
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    handle = kernel32.CreateMutexW(None, True, _WIN_MUTEX_NAME)
    last = kernel32.GetLastError()
    if not handle or last == _ERROR_ALREADY_EXISTS:
        if handle:
            kernel32.CloseHandle(handle)
        return False
    _win_mutex = handle
    _write_pid()
    return True


def _release_windows() -> None:
    global _win_mutex
    if _win_mutex is None:
        return
    import ctypes

    try:
        ctypes.windll.kernel32.ReleaseMutex(_win_mutex)
        ctypes.windll.kernel32.CloseHandle(_win_mutex)
    except Exception:
        pass
    _win_mutex = None
    try:
        os.remove(_LOCK_PATH)
    except OSError:
        pass


# --- public API -------------------------------------------------------------
def acquire() -> bool:
    """Try to become the single instance. Registers release() at exit on success."""
    got = _acquire_windows() if IS_WINDOWS else _acquire_posix()
    if got:
        atexit.register(release)
    return got


def release() -> None:
    """Drop the lock. Safe to call multiple times."""
    if IS_WINDOWS:
        _release_windows()
    else:
        _release_posix()


def holder_pid() -> int | None:
    """PID currently recorded in the lock file, or None if unreadable/empty."""
    try:
        with open(_LOCK_PATH) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    if IS_WINDOWS:
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
