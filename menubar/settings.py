"""Merged settings for the menu-bar app.

Defaults come from the existing ``config.CONFIG`` (env / .env). The user's
runtime choices made from the menu-bar UI are persisted via ``state.py`` (the
same ``~/.config/wisper-free/state.json`` the CLI already uses) and layered
on top. This way the menu-bar app and the CLI app share one source of truth and
the existing code is never modified.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Make ../experiment importable so we can reuse the original modules
# (config, state, …) without copying or modifying them.
_ROOT = Path(__file__).resolve().parent.parent / "experiment"
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from config import CONFIG  # noqa: E402
from state import load_state, save_state  # noqa: E402

# The keys the menu-bar UI is allowed to read/write, with their defaults.
# Anything else in state.json (e.g. an account session) is left untouched.
DEFAULTS: dict = {
    "model": CONFIG.whisper_model,
    "cleanup": CONFIG.use_llm_cleanup,
    "hotkey": CONFIG.hotkey,
    "ollama_model": CONFIG.ollama_model,
    "language": CONFIG.language or "",
    "inject_text": CONFIG.inject_text,
    "play_sounds": CONFIG.play_sounds,
    "sound_volume": getattr(CONFIG, "sound_volume", 1.0),
    "pause_media": getattr(CONFIG, "pause_media", True),
    "partial_interval": CONFIG.partial_interval,
}

_BOOL_KEYS = {"cleanup", "inject_text", "play_sounds", "pause_media"}
_FLOAT_KEYS = {"partial_interval", "sound_volume"}


def get_settings() -> dict:
    """Return DEFAULTS with any persisted overrides applied."""
    merged = dict(DEFAULTS)
    saved = load_state()
    for key in DEFAULTS:
        if key in saved:
            merged[key] = saved[key]
    return merged


def update_settings(**changes) -> dict:
    """Coerce + persist the given setting changes; returns the new settings."""
    clean: dict = {}
    for key, value in changes.items():
        if key not in DEFAULTS:
            continue
        if key in _BOOL_KEYS:
            clean[key] = _to_bool(value)
        elif key in _FLOAT_KEYS:
            try:
                num = float(value)
            except (TypeError, ValueError):
                continue
            clean[key] = max(0.0, min(1.0, num)) if key == "sound_volume" else num
        else:
            clean[key] = value
    if clean:
        save_state(**clean)
    return get_settings()


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}
