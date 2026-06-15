"""Manage the 'Open at Login' / 'Run at startup' entry for Wisper Free.

- macOS: a System Events (AppleScript) Login Item. Only works for a built
  ``Wisper Free.app`` bundle; in development there's no bundle to register, so
  ``is_available()`` returns False and onboarding shows guidance instead.
- Windows: a per-user registry Run key
  (``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``) pointing at the
  packaged ``.exe``. Only offered when frozen (a dev ``python`` run has nothing
  stable to launch at login).

The public surface (``is_available``/``is_enabled``/``enable``/``disable``/
``status``) is the same on both; ``server.py`` calls it platform-agnostically.
"""
from __future__ import annotations

import os
import subprocess
import sys

from backend import IS_MAC, IS_WINDOWS

APP_NAME = "Wisper Free"

# Registry value name for the Windows Run key (no spaces avoids quoting issues).
_WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_WIN_VALUE_NAME = "WisperFree"


def app_path() -> str | None:
    """Path to the launchable app: the .app bundle on macOS, the .exe on Windows
    (both only when frozen), else None."""
    if IS_WINDOWS:
        return os.path.realpath(sys.executable) if getattr(sys, "frozen", False) else None
    if getattr(sys, "frozen", False):
        p = os.path.realpath(sys.executable)
        while p and p != "/":
            if p.endswith(".app"):
                return p
            p = os.path.dirname(p)
    # Fall back to an installed copy if present.
    for cand in ("/Applications/Wisper Free.app",
                 os.path.expanduser("~/Applications/Wisper Free.app")):
        if os.path.isdir(cand):
            return cand
    return None


def is_available() -> bool:
    return app_path() is not None


# --- macOS (System Events Login Item) --------------------------------------
def _osa(script: str):
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=5)
        return r.returncode == 0, (r.stdout or r.stderr).strip()
    except Exception as exc:  # pragma: no cover
        return False, str(exc)


def _mac_is_enabled() -> bool:
    ok, out = _osa('tell application "System Events" to get the name of every login item')
    if not ok:
        return False
    names = [n.strip() for n in out.split(",")]
    return APP_NAME in names


def _mac_enable() -> bool:
    path = app_path()
    if not path:
        return False
    script = (
        'tell application "System Events"\n'
        f'  if not (exists login item "{APP_NAME}") then\n'
        f'    make login item at end with properties '
        f'{{name:"{APP_NAME}", path:"{path}", hidden:true}}\n'
        '  end if\n'
        'end tell'
    )
    ok, _ = _osa(script)
    return ok


def _mac_disable() -> bool:
    ok, _ = _osa(f'tell application "System Events" to delete login item "{APP_NAME}"')
    return ok


# --- Windows (HKCU Run key) -------------------------------------------------
def _win_is_enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as key:
            winreg.QueryValueEx(key, _WIN_VALUE_NAME)
        return True
    except Exception:
        return False


def _win_enable() -> bool:
    path = app_path()
    if not path:
        return False
    try:
        import winreg

        # Quote the path so spaces in the install dir don't split the command.
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as key:
            winreg.SetValueEx(key, _WIN_VALUE_NAME, 0, winreg.REG_SZ, f'"{path}"')
        return True
    except Exception:
        return False


def _win_disable() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, _WIN_VALUE_NAME)
        return True
    except FileNotFoundError:
        return True  # already absent
    except Exception:
        return False


# --- platform-agnostic public surface --------------------------------------
def is_enabled() -> bool:
    if not is_available():
        return False
    return _win_is_enabled() if IS_WINDOWS else _mac_is_enabled()


def enable() -> bool:
    return _win_enable() if IS_WINDOWS else _mac_enable()


def disable() -> bool:
    return _win_disable() if IS_WINDOWS else _mac_disable()


def status() -> dict:
    return {
        "available": is_available(),
        "enabled": is_available() and is_enabled(),
        "path": app_path() or "",
    }
