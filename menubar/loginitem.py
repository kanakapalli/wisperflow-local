"""Manage the macOS 'Open at Login' entry for Wisper Free.

Uses System Events (AppleScript) to add/remove a Login Item. This only works
for a built ``Wisper Free.app`` bundle — in development (``python -m
menubar.menu_app``) there is no app bundle to register, so ``is_available()``
returns False and the onboarding UI shows guidance instead.
"""
from __future__ import annotations

import os
import subprocess
import sys

APP_NAME = "Wisper Free"


def app_path() -> str | None:
    """Path to the Wisper Free.app bundle if we're running as one, else None."""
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


def _osa(script: str):
    try:
        r = subprocess.run(["osascript", "-e", script],
                           capture_output=True, text=True, timeout=5)
        return r.returncode == 0, (r.stdout or r.stderr).strip()
    except Exception as exc:  # pragma: no cover
        return False, str(exc)


def is_enabled() -> bool:
    ok, out = _osa('tell application "System Events" to get the name of every login item')
    if not ok:
        return False
    names = [n.strip() for n in out.split(",")]
    return APP_NAME in names


def enable() -> bool:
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


def disable() -> bool:
    ok, _ = _osa(f'tell application "System Events" to delete login item "{APP_NAME}"')
    return ok


def status() -> dict:
    return {
        "available": is_available(),
        "enabled": is_available() and is_enabled(),
        "path": app_path() or "",
    }
