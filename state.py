"""Tiny persisted state for remembering the user's last choices.

The first time you pick a model (via the startup picker or `--model`), it's
saved here so every later launch — including the auto-start on login — reuses
it with no prompt. Lives outside the repo so it survives independent of the
working directory the app is launched from.
"""
from __future__ import annotations

import json
import os

STATE_PATH = os.path.expanduser("~/.config/wisperflow-local/state.json")


def load_state() -> dict:
    """Return the saved state dict (empty if none / unreadable)."""
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(**changes) -> None:
    """Merge `changes` into the saved state and write it back."""
    state = load_state()
    state.update(changes)
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
