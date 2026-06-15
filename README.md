# wisper-free

A fully **on-device** Wispr Flow clone for Apple Silicon Macs. Hold a key,
speak, release — your words are transcribed locally with Whisper (Apple MLX)
and pasted into whatever app has focus. Optional local LLM cleanup via Ollama.
No cloud, no API keys, no network round-trips.

```
hold HOTKEY ──▶ record mic ──▶ live partial transcripts (streaming)
release    ──▶ final Whisper pass ──▶ [optional LLM cleanup] ──▶ paste into focused app
```

## Requirements

- Apple Silicon Mac (M1/M2/M3/M4)
- Python 3.10+
- [Homebrew](https://brew.sh) (for `portaudio`)
- (optional) [Ollama](https://ollama.com) for text cleanup

## Setup

```bash
brew install portaudio                 # audio backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                   # tweak model / hotkey if you like
```

### Hugging Face auth (optional)

The Whisper models live under [mlx-community](https://hf.co/mlx-community) and
are **public — no token required**. If you still want auth (gated models, or to
avoid anonymous rate limits), the right way for a local CLI is a
**Personal Access Token (read scope)**, *not* OAuth:

```bash
hf auth login                # paste a read token from hf.co/settings/tokens
```

> Note: `huggingface-cli` is deprecated in huggingface_hub 1.x — use the `hf`
> CLI (`hf auth login`). It ships with the `huggingface_hub[cli]` dependency.

This stores the token securely in `~/.cache/huggingface` — never in the repo.
Alternatively set `HF_TOKEN=...` in `.env`. Get a token at
<https://huggingface.co/settings/tokens>.

> **Why not OAuth?** OAuth ("Sign in with Hugging Face") is designed for web
> apps and Spaces that act on behalf of a user in a browser. A local dictation
> tool just needs to download model weights, which is exactly what a read-scoped
> PAT does — simpler and with no callback server to run.

### Pre-download the model (optional but recommended)

```bash
python experiment/download_model.py   # grabs the main + partial models into the HF cache
```

Otherwise the first run downloads them lazily during warm-up.

## macOS permissions

The first run will prompt for two permissions (System Settings → Privacy &
Security). Grant them to your terminal (or the Python binary):

- **Microphone** — to record you.
- **Accessibility** — so the global hotkey and Cmd+V paste work.

## Run

```bash
source .venv/bin/activate
python experiment/app.py
```

On startup an **arrow-key picker** lets you choose a Whisper model (it shows
each model's size and whether it's already downloaded). Pick one with **↑/↓**
and **Enter**; if it isn't cached yet it downloads once, then loads from disk.

The **first model you pick is remembered** (saved to
`~/.config/wisper-free/state.json`), so every later `python experiment/app.py` starts
with it immediately — no picker. To set or change everything from the command
line instead of the prompts:

```bash
python experiment/app.py --model small      # short name (or a full HF repo id); remembered
python experiment/app.py --cleanup          # enable LLM cleanup, no prompt
python experiment/app.py --no-cleanup       # disable LLM cleanup, no prompt
python experiment/app.py --pick             # force the picker to choose a different model
python experiment/app.py --no-pick          # never prompt; use remembered/config defaults
```

Short names: `base`, `small`, `medium`, `large-v3-turbo`, `large-v3`.

Then hold **Right Option** (default `alt_r`) and talk; release to inject. Press
**Esc** (or Ctrl+C) to quit.

## Start automatically at login

To have the app open in a Terminal window every time you log in (using your
remembered model + cleanup choice, no prompts):

```bash
experiment/install-autostart.sh   # installs a LaunchAgent; test now: launchctl start com.wisperfree.dictation
experiment/uninstall-autostart.sh # remove it
```

It launches inside **Terminal.app** on purpose — the hotkey/paste need
Accessibility and the mic needs Microphone permission, both of which you grant
to Terminal, so running there reuses those grants. Pick a model once (run
`python experiment/app.py` by hand, or `experiment/run.sh --pick`) before relying on auto-start.

> Models are downloaded **once** into `~/.cache/huggingface` and afterwards
> loaded directly from that local path — there is no re-download on each run.

## Configuration

Everything is set in `.env` (see `.env.example`). Highlights:

| Setting | Default | Notes |
|---|---|---|
| `WHISPER_MODEL` | `mlx-community/whisper-large-v3-turbo` | pre-selected default in the picker |
| `ASK_MODEL` | `true` | `false` = skip picker, use `WHISPER_MODEL` |
| `PARTIAL_MODEL` | _(empty)_ | optional fast model for partials; empty = reuse selected model |
| `HOTKEY` | `alt_r` | pynput key name (`cmd_r`, `ctrl_r`, …) |
| `ASK_CLEANUP` | `true` | ask yes/no at startup whether to clean up transcripts |
| `USE_LLM_CLEANUP` | `false` | default answer to that prompt (`ollama pull gemma3:4b`) |
| `OLLAMA_MODEL` | `gemma3:4b` | local cleanup model |
| `INJECT_TEXT` | `true` | `false` = print only, no paste |
| `LANGUAGE` | `en` | empty = auto-detect |

### Model trade-offs (latency vs. accuracy)

| Model | Rel. speed | Use when |
|---|---|---|
| `whisper-small-mlx` | fastest | M1, lowest latency, live partials |
| `whisper-large-v3-turbo` | fast | **default** — great balance |
| `whisper-large-v3-mlx` | slowest | maximum accuracy |

### LLM cleanup (Gemma)

After you pick a model, the app asks **yes/no whether to clean up the
transcript**. Say yes and each dictation is post-processed by the local
**Gemma** model (via Ollama) to fix punctuation/capitalisation and strip
fillers — fully on-device. Pull it once:

```bash
ollama pull gemma3:4b
```

If Gemma isn't pulled / Ollama isn't running, cleanup quietly disables itself
and you get the raw transcript. Set `ASK_CLEANUP=false` to skip the prompt and
use `USE_LLM_CLEANUP` directly; change the model with `OLLAMA_MODEL`.

## How the "streaming" works

True Whisper streaming is tricky (it's a 30s-window model), so this uses
**rolling re-transcription**: while you hold the key, a background thread
snapshots the growing audio buffer every `PARTIAL_INTERVAL` seconds and
transcribes it, printing the partial in place. On release, the full buffer gets
one final pass. Because partials run while you speak, most of the latency is
hidden — the final pass only has to confirm. By default both use the model you
picked; set `PARTIAL_MODEL` to a smaller model if you want snappier partials
with a heavier final model.

## Files

| File | Role |
|---|---|
| `app.py` | hotkey orchestration + streaming loop |
| `model_picker.py` | startup arrow-key model picker + download/caching |
| `recorder.py` | mic capture (16 kHz mono) |
| `transcriber.py` | mlx-whisper wrapper (partial + final) |
| `cleanup.py` | optional Ollama LLM cleanup |
| `inject.py` | clipboard + Cmd+V paste into focused app |
| `config.py` | settings (reads `.env`) |
| `state.py` | remembers your last model + cleanup choice |
| `download_model.py` | pre-fetch models from Hugging Face |
| `run.sh` | launcher used by the login auto-start |
| `install-autostart.sh` / `uninstall-autostart.sh` | add/remove the login LaunchAgent |

## Troubleshooting

- **No paste / hotkey ignored** → grant **Accessibility** to your terminal.
- **Silent recordings** → grant **Microphone**; check input device in System Settings.
- **`PortAudioError`** → `brew install portaudio` and recreate the venv.
- **First run is slow** → it's downloading + compiling the model; subsequent runs are fast.
