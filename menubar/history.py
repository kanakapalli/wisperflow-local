"""Transcript history store.

Every finished dictation is appended here so the Dashboard can show a log of
everything you've transcribed. Stored as JSON next to the shared state file,
outside the repo, so it survives reinstalls and is independent of launch cwd.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime

HISTORY_PATH = os.path.expanduser("~/.config/wisper-free/history.json")
MAX_ENTRIES = 2000


def _read() -> list:
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(entries: list) -> None:
    os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(entries[-MAX_ENTRIES:], f, indent=2)


def add(
    text: str,
    model: str = "",
    cleaned: bool = False,
    duration: float = 0.0,
    took: float = 0.0,
) -> None:
    """Append one transcript entry.

    ``duration`` is the length of the recording in seconds; ``took`` is how long
    the transcription model ran in seconds.
    """
    if not text or not text.strip():
        return
    entries = _read()
    entries.append(
        {
            "ts": time.time(),
            "when": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "text": text.strip(),
            "model": model,
            "cleaned": cleaned,
            "chars": len(text.strip()),
            "duration": round(float(duration), 2),
            "took": round(float(took), 2),
        }
    )
    _write(entries)


def all_entries(newest_first: bool = True) -> list:
    entries = _read()
    return list(reversed(entries)) if newest_first else entries


def clear() -> None:
    _write([])


def stats() -> dict:
    entries = _read()
    return {
        "count": len(entries),
        "chars": sum(int(e.get("chars", 0)) for e in entries),
        "words": sum(len(str(e.get("text", "")).split()) for e in entries),
    }
