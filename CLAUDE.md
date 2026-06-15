# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A fully on-device dictation tool (local Wispr Flow clone) for Apple Silicon Macs.
Hold a hotkey → record mic → transcribe locally with Whisper (Apple MLX) → optional
local LLM cleanup → paste into the focused app. No cloud, no network round-trips.

## Commands

All Python runs through the project venv (`.venv`). Either `source .venv/bin/activate` first
or call `./.venv/bin/python` directly.

```bash
# One-time setup
brew install portaudio
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# The original CLI app and its modules live in experiment/ (the menu-bar app in
# menubar/ reuses those same modules). Run the CLI from the experiment/ folder:

# Run (first launch shows an arrow-key model picker; the choice is REMEMBERED
# in ~/.config/wisper-free/state.json, so later launches skip the picker)
python experiment/app.py
python experiment/app.py --model small                   # short name or full repo; remembered
python experiment/app.py --cleanup / --no-cleanup        # set LLM cleanup without the prompt
python experiment/app.py --pick                          # force the picker to re-choose
python experiment/app.py --no-pick                       # never prompt; use remembered/config

# Start automatically in a Terminal at every login (uses the remembered choices)
experiment/install-autostart.sh                           # experiment/uninstall-autostart.sh to remove

# Pre-fetch models without running the app
python experiment/download_model.py                       # downloads CONFIG models
python experiment/download_model.py mlx-community/whisper-small-mlx   # specific repo(s)
```

There is no test suite or linter. To verify the STT pipeline **without a mic** (the
pattern used during development), synthesize audio with macOS `say` and transcribe it:

```bash
say -o /tmp/t.aiff "the quick brown fox"
./.venv/bin/python -c "import sys; sys.path.insert(0, 'experiment'); \
import mlx_whisper, model_picker as mp; \
p=mp.ensure_downloaded('mlx-community/whisper-small-mlx'); \
print(mlx_whisper.transcribe('/tmp/t.aiff', path_or_hf_repo=p, language='en')['text'])"
```

## Architecture

Hold-to-talk flow orchestrated by `app.py` (`Dictation` class):

1. `model_picker.pick_model()` (startup) → user picks a repo → `ensure_downloaded()` returns a
   **local snapshot path**.
2. Press hotkey → `recorder.Recorder` opens a 16 kHz mono `sounddevice` stream, appending frames
   to an in-memory buffer.
3. A background thread re-transcribes the growing buffer every `PARTIAL_INTERVAL`s ("streaming"
   partials printed in place). This is rolling re-transcription, not true streaming — Whisper is a
   30 s-window model, so we re-run it on the accumulating buffer.
4. Release hotkey → `recorder.stop()` returns the full buffer → `transcriber.transcribe_final()` →
   optional `cleanup.Cleaner` (Ollama) → `inject.paste_text()`.

Module roles: `recorder` (mic) · `transcriber` (mlx-whisper wrapper) · `cleanup` (optional Ollama LLM) ·
`inject` (clipboard + Cmd+V) · `config` (settings) · `model_picker` (picker + download/caching) ·
`state` (remembers last model + cleanup choice).

### Key design decisions (read before changing)

- **Models are loaded by LOCAL PATH, not repo id.** `app.main()` resolves the chosen repo to its
  cached snapshot dir via `model_picker.ensure_downloaded()` and passes that path to `Transcriber`.
  Passing a repo id instead makes mlx-whisper hit the HF hub on every call and print noisy
  "Fetching 4 files" lines. `model_picker` calls `disable_progress_bars()` at import for the same
  reason. Keep this — it's the fix for the "downloading every time" confusion.
- **Choices are remembered across runs.** `state.py` persists the picked model and cleanup
  flag to `~/.config/wisper-free/state.json`. `app.main()` precedence is: explicit CLI
  flag (`--model`/`--cleanup`/`--pick`) > saved state > interactive prompt (first run) > config
  default. This is what lets the login auto-start (`run.sh`, via `install-autostart.sh`) start
  with no prompt. Kept outside the repo dir so it's independent of launch cwd.
- **Single-model by default.** The selected model is used for both partials and final pass.
  `CONFIG.partial_model` is empty by default; set it (e.g. `whisper-small-mlx`) only to use a
  separate faster model for partials. Don't reintroduce a hardcoded second model.
- **`mlx_whisper.transcribe` accepts either a numpy float32 16 kHz array or a path.** The live
  pipeline feeds the in-memory array (no temp files); headless tests pass a file path.
- **`Transcriber` serializes all calls with a lock** because MLX is GPU-bound and partial + final
  runs must not overlap.
- **First call is a cold start** (model load + Metal kernel compile, multiple seconds). `run()`
  calls `warmup()` with a silent clip so the first real dictation is fast. Warm latency is what
  matters (measured ~350 ms for small, ~1.2 s for large-v3-turbo on a 5 s clip).

### Configuration

All config lives in `config.py` as the `CONFIG` singleton, overridable via `.env` (see
`.env.example`) or real env vars. Notable: `WHISPER_MODEL`, `ASK_MODEL`, `HOTKEY` (pynput key name
like `alt_r`), `USE_LLM_CLEANUP` (+ `ollama pull <model>`), `INJECT_TEXT`, `LANGUAGE`.

### macOS permissions (cannot be automated or tested headlessly)

The mic and hotkey/paste paths require OS-level grants the user must give manually:

- **Accessibility** (for the terminal app running Python) — required for the global hotkey and
  Cmd+V paste. Without it pynput prints `This process is not trusted!` and the hotkey silently does
  nothing (and Esc-to-quit won't work either — use Ctrl+C). Requires fully quitting and relaunching
  the terminal after granting.
- **Microphone** — prompted on first recording.

The picker and transcription work without these; only `recorder` and `inject` need them, so they
can only be validated by running interactively.

### Hugging Face auth

Whisper repos under `hf.co/mlx-community` are **public — no token needed**. For gated models or
higher rate limits, use `hf auth login` (the `hf` CLI; `huggingface-cli` is deprecated in
huggingface_hub 1.x) or set `HF_TOKEN` in `.env`. `CONFIG.hf_token` is read but never hardcoded.
