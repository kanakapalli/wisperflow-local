"""Interactive Whisper-model picker shown at startup.

Lists a curated set of MLX Whisper models with their size and download
status, lets you choose one with the arrow keys, downloads it ONCE if it
isn't cached yet, and returns the LOCAL snapshot path. Loading mlx-whisper
from that path means no repeated "Fetching 4 files" hub chatter on every run.
"""
from __future__ import annotations

import sys

from huggingface_hub import snapshot_download
from huggingface_hub.utils import disable_progress_bars, enable_progress_bars

# Silence the per-load "Fetching N files" / "Download complete" bars. We
# re-enable them only around a genuine first-time download (see below).
disable_progress_bars()

# Curated, ordered fastest -> most accurate. Sizes are approximate on-disk.
MODELS = [
    {"repo": "mlx-community/whisper-base-mlx",       "label": "base",           "size": "~150 MB", "note": "fastest, lowest accuracy"},
    {"repo": "mlx-community/whisper-small-mlx",      "label": "small",          "size": "~480 MB", "note": "fast, great for M1 / live partials"},
    {"repo": "mlx-community/whisper-medium-mlx",     "label": "medium",         "size": "~1.5 GB", "note": "more accurate, slower"},
    {"repo": "mlx-community/whisper-large-v3-turbo", "label": "large-v3-turbo", "size": "~1.6 GB", "note": "recommended — best speed/accuracy balance"},
    {"repo": "mlx-community/whisper-large-v3-mlx",   "label": "large-v3",       "size": "~3 GB",   "note": "most accurate, heaviest"},
]


# Short aliases so `--model small` works as well as the full repo id.
LABEL_TO_REPO = {m["label"]: m["repo"] for m in MODELS}


def resolve_repo(name: str) -> str:
    """Map a short label (e.g. "small") to its full repo id; pass repos through."""
    return LABEL_TO_REPO.get(name, name)


def _cached_path(repo: str) -> str | None:
    """Local snapshot path if the model is fully downloaded, else None."""
    try:
        return snapshot_download(repo, local_files_only=True)
    except Exception:
        return None


def is_cached(repo: str) -> bool:
    return _cached_path(repo) is not None


def ensure_downloaded(repo: str) -> str:
    """Return the local snapshot path, downloading once if necessary."""
    path = _cached_path(repo)
    if path:
        return path
    print(f"\n⬇  Downloading {repo} (one-time)…", flush=True)
    enable_progress_bars()
    try:
        path = snapshot_download(repo)
    finally:
        disable_progress_bars()
    print("✓  Download complete.\n", flush=True)
    return path


def _title(m: dict) -> str:
    mark = "✓ downloaded   " if is_cached(m["repo"]) else "⬇ will download"
    return f'{m["label"]:<15} {m["size"]:>8}  ·  {mark}  ·  {m["note"]}'


def pick_model(default_repo: str) -> str:
    """Show the interactive picker and return the chosen repo id.

    Falls back to a numbered prompt (or the default) when there's no TTY or
    questionary isn't installed.
    """
    if not sys.stdin.isatty():
        return default_repo

    try:
        import questionary
    except ImportError:
        return _numbered_fallback(default_repo)

    choices = [questionary.Choice(_title(m), value=m["repo"]) for m in MODELS]
    default_choice = next((c for c in choices if c.value == default_repo), choices[0])
    answer = questionary.select(
        "Choose a Whisper model  (↑/↓ to move, Enter to select):",
        choices=choices,
        default=default_choice,
        qmark="🎙️",
        instruction=" ",
    ).ask()
    # answer is None if the user hit Ctrl+C.
    return answer or default_repo


def ask_cleanup(default: bool = False) -> bool:
    """Ask whether to run LLM cleanup on the transcript. Returns the choice.

    Falls back to `default` when there's no TTY or questionary is missing.
    """
    if not sys.stdin.isatty():
        return default

    try:
        import questionary
    except ImportError:
        try:
            raw = input(
                f"Clean up transcript with the LLM? [{'Y/n' if default else 'y/N'}]: "
            ).strip().lower()
        except EOFError:
            return default
        if not raw:
            return default
        return raw in {"y", "yes"}

    answer = questionary.confirm(
        "Clean up the transcript with Gemma after each dictation?",
        default=default,
        qmark="🧹",
    ).ask()
    # answer is None if the user hit Ctrl+C.
    return default if answer is None else answer


def _numbered_fallback(default_repo: str) -> str:
    print("\nChoose a Whisper model:")
    for i, m in enumerate(MODELS, 1):
        mark = "✓" if is_cached(m["repo"]) else " "
        print(f"  [{i}] {mark} {m['label']:<15} {m['size']:>8}  — {m['note']}")
    try:
        raw = input(f"Number [Enter = {default_repo.split('/')[-1]}]: ").strip()
        if raw:
            return MODELS[int(raw) - 1]["repo"]
    except (ValueError, IndexError, EOFError):
        pass
    return default_repo
