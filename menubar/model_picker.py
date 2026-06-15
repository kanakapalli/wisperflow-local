"""Backend-aware Whisper-model catalog + downloader for the menu-bar app.

Shadows ``experiment/model_picker.py`` for the menu-bar app (``menubar/`` is
first on ``sys.path``). Same public surface the app already uses
(``MODELS``, ``resolve_repo``, ``ensure_downloaded``, ``is_cached``,
``pick_model``, ``ask_cleanup``) but the model list is chosen by the active
:data:`backend.BACKEND`:

  - ``mlx``    → ``mlx-community/whisper-*`` repos (MLX format, Apple Silicon).
  - ``faster`` → CTranslate2 repos that ``faster_whisper`` can load.

Both backends download from Hugging Face the same way (``snapshot_download``),
so adding a custom repo from the UI keeps working — it just has to be in the
current backend's format. ``resolve_repo`` also *normalises across backends*:
a model saved as an MLX repo (e.g. the config default) is mapped to the
equivalent CTranslate2 repo on Windows, and vice-versa, by its size token.
"""
from __future__ import annotations

import sys

from huggingface_hub import snapshot_download
from huggingface_hub.utils import disable_progress_bars, enable_progress_bars

from backend import BACKEND

# Silence the per-load "Fetching N files" bars; re-enabled only around a genuine
# first-time download (see ensure_downloaded).
disable_progress_bars()

# Curated, ordered fastest -> most accurate, per backend. Labels + sizes are kept
# identical across backends so a remembered choice maps cleanly (see _size_token).
_MLX_MODELS = [
    {"repo": "mlx-community/whisper-base-mlx",       "label": "base",           "size": "~150 MB", "note": "fastest, lowest accuracy"},
    {"repo": "mlx-community/whisper-small-mlx",      "label": "small",          "size": "~480 MB", "note": "fast, great for M1 / live partials"},
    {"repo": "mlx-community/whisper-medium-mlx",     "label": "medium",         "size": "~1.5 GB", "note": "more accurate, slower"},
    {"repo": "mlx-community/whisper-large-v3-turbo", "label": "large-v3-turbo", "size": "~1.6 GB", "note": "recommended — best speed/accuracy balance"},
    {"repo": "mlx-community/whisper-large-v3-mlx",   "label": "large-v3",       "size": "~3 GB",   "note": "most accurate, heaviest"},
]

# CTranslate2 repos for faster-whisper (Windows / Linux / Intel Mac).
_FASTER_MODELS = [
    {"repo": "Systran/faster-whisper-base",              "label": "base",           "size": "~145 MB", "note": "fastest, lowest accuracy"},
    {"repo": "Systran/faster-whisper-small",             "label": "small",          "size": "~480 MB", "note": "fast, good for live partials"},
    {"repo": "Systran/faster-whisper-medium",            "label": "medium",         "size": "~1.5 GB", "note": "more accurate, slower"},
    {"repo": "deepdml/faster-whisper-large-v3-turbo-ct2","label": "large-v3-turbo", "size": "~1.6 GB", "note": "recommended — best speed/accuracy balance"},
    {"repo": "Systran/faster-whisper-large-v3",          "label": "large-v3",       "size": "~3 GB",   "note": "most accurate, heaviest"},
]

MODELS = _MLX_MODELS if BACKEND == "mlx" else _FASTER_MODELS

# Short aliases so a saved/typed "small" works as well as a full repo id.
LABEL_TO_REPO = {m["label"]: m["repo"] for m in MODELS}

# Size tokens, longest-first so "large-v3-turbo" wins over "large-v3".
_SIZE_TOKENS = ["large-v3-turbo", "large-v3", "medium", "small", "base"]


def _size_token(name: str) -> str | None:
    """Pull the model-size token out of any MLX/CT2/short name, or None."""
    low = name.lower()
    for tok in _SIZE_TOKENS:
        if tok in low:
            return tok
    return None


def resolve_repo(name: str) -> str:
    """Map any name to a repo for the CURRENT backend.

    - A known short label ("small") -> that backend's repo.
    - A full repo of the *other* backend (e.g. an MLX repo saved on macOS, now
      running faster-whisper on Windows) -> the same-size repo for this backend.
    - Anything else (a custom, already-correct repo) -> passed through unchanged.
    """
    if not name:
        return name
    if name in LABEL_TO_REPO:
        return LABEL_TO_REPO[name]
    # Already a repo for this backend's catalog? Keep it.
    if any(name == m["repo"] for m in MODELS):
        return name
    # Cross-backend normalisation by size token.
    tok = _size_token(name)
    if tok and tok in LABEL_TO_REPO:
        return LABEL_TO_REPO[tok]
    return name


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
    """Interactive picker; returns the chosen repo id. Falls back to the default
    when there's no TTY or questionary isn't installed."""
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
    return answer or default_repo


def ask_cleanup(default: bool = False) -> bool:
    """Ask whether to run LLM cleanup on the transcript. Returns the choice."""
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
