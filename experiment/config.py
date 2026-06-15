"""Central configuration for the local Wispr Flow clone.

All values can be overridden via a .env file (see .env.example) or real
environment variables. Nothing here is secret except HF_TOKEN, which is
read from the environment / Hugging Face cache and never hardcoded.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

# Load .env from the project root if present (does not override real env vars).
load_dotenv()


def _get_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Config:
    # --- Speech-to-text (Whisper via MLX) ---------------------------------
    # Any repo under https://hf.co/mlx-community works. Trade-offs:
    #   whisper-small-mlx        ~ fastest, good for M1 / live partials
    #   whisper-large-v3-turbo   ~ best speed/accuracy balance (default)
    #   whisper-large-v3-mlx     ~ most accurate, heaviest
    whisper_model: str = os.getenv("WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo")
    # Optional separate (smaller) model for the live partials while you speak.
    # Empty by default -> partials reuse the selected model, so only ONE model
    # is ever downloaded. Set e.g. mlx-community/whisper-small-mlx to override.
    partial_model: str | None = os.getenv("PARTIAL_MODEL", "") or None
    language: str | None = os.getenv("LANGUAGE", "en") or None  # set "" for auto-detect
    # Show the interactive model picker at startup. False -> use whisper_model.
    ask_model: bool = _get_bool("ASK_MODEL", True)

    # --- Hugging Face auth -------------------------------------------------
    # Optional. The mlx-community whisper repos are public, so this is only
    # needed for gated models or to avoid anonymous rate limits.
    # Preferred: run `hf auth login` (stored in ~/.cache/huggingface).
    # Fallback: set HF_TOKEN in your .env.
    hf_token: str | None = os.getenv("HF_TOKEN") or None

    # --- Audio capture -----------------------------------------------------
    sample_rate: int = 16_000          # Whisper expects 16 kHz mono
    channels: int = 1
    # How often (seconds) to re-transcribe the buffer for a live partial.
    partial_interval: float = float(os.getenv("PARTIAL_INTERVAL", "1.2"))

    # --- Hotkey (hold-to-talk) --------------------------------------------
    # pynput key name held down to record. Examples: "alt_r" (Right Option),
    # "cmd_r" (Right Command), "ctrl_r". Release to transcribe + inject.
    hotkey: str = os.getenv("HOTKEY", "alt_r")

    # --- LLM cleanup (optional, via Ollama) -------------------------------
    # use_llm_cleanup is the *default* answer to the startup yes/no prompt;
    # the prompt (when run in a terminal) has the final say. Cleanup runs the
    # local Gemma model — pull it once with `ollama pull gemma3:4b`.
    use_llm_cleanup: bool = _get_bool("USE_LLM_CLEANUP", False)
    # Ask at startup whether to clean up the transcript. False -> use
    # use_llm_cleanup without prompting.
    ask_cleanup: bool = _get_bool("ASK_CLEANUP", True)
    ollama_model: str = os.getenv("OLLAMA_MODEL", "gemma3:4b")
    ollama_host: str = os.getenv("OLLAMA_HOST", "http://localhost:11434")

    # --- Output ------------------------------------------------------------
    # If True, paste into the focused app via Cmd+V. If False, only print.
    inject_text: bool = _get_bool("INJECT_TEXT", True)
    # Play sounds/start.mp3 when recording begins and sounds/end.mp3 when it
    # stops (via macOS `afplay`). Set False for silent operation.
    play_sounds: bool = _get_bool("PLAY_SOUNDS", True)


CONFIG = Config()
