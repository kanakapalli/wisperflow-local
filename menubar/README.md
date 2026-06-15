# Wisper Free — menu-bar / tray app (Tier 1)

A **menu-bar** (macOS) / **system-tray** (Windows · Linux) front-end for the
local dictation tool. Everything new lives in this `menubar/` folder; the
`experiment/` CLI modules are left untouched.

## Cross-platform: which engine runs where

The transcription backend is chosen automatically at startup (see
[`backend.py`](backend.py)):

| Platform | Backend | Models (Hugging Face) |
|---|---|---|
| Apple Silicon macOS | **MLX** (`mlx_whisper`, Mac GPU) | `mlx-community/whisper-*` |
| Windows / Linux / Intel Mac | **faster-whisper** (CTranslate2, CPU or NVIDIA CUDA) | `Systran/faster-whisper-*`, `deepdml/...turbo-ct2` |

Both download from Hugging Face the same way and remember your choice in
`state.json`. A model saved on one platform (e.g. an MLX repo) is auto-mapped to
the equivalent repo for the current backend by its size token, so switching
machines "just works". Force a backend for testing with `WHISPER_BACKEND=mlx|faster`.

The macOS-only platform modules (`transcriber`, `model_picker`, `inject`,
`sounds`, `media`) have cross-platform versions **in this folder** that shadow
the `experiment/` originals (menubar/ is first on `sys.path`).

A 🎙️ icon sits in the menu bar / tray. Clicking it shows:

```
Status: Ready — hold your hotkey to talk
Model ▸           ← toggle which Whisper model is active (checkmark = current)
─────
Dashboard         ← opens the transcript-history screen in your browser
Settings          ← opens the settings screen in your browser
─────
Logout            ← signs out / resets saved preferences (history kept)
Quit
```

The menu-bar icon reflects the live state: 🎙️ idle · ⏳ loading · 🔴 recording ·
✍️ transcribing · ⚠️ error.

## Run it (development)

`menubar/requirements.txt` is **self-contained and cross-platform** (it carries
the right per-OS markers), so install just that one file:

**macOS:**
```bash
pip install -r menubar/requirements.txt
python -m menubar          # or: python -m menubar.menu_app
```
Grant **Microphone** and **Accessibility** when prompted (Accessibility is
required for the global hotkey + auto-paste).

**Windows:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r menubar/requirements.txt
python -m menubar          # launches the system-tray app
```
There's no Accessibility/TCC gate on Windows — the global hotkey and Ctrl+V paste
work without a grant. Windows 10/11 may prompt once for **microphone** access on
the first recording. A local **Ollama** install is only needed if you enable LLM
cleanup. NVIDIA GPUs are used automatically when the CUDA runtime is present;
otherwise it runs on CPU.

`python -m menubar` auto-dispatches: rumps menu-bar app on macOS, pystray tray
app elsewhere. The hotkey defaults to Right Option (`alt_r`) and is changeable in
Settings.

> Only one instance can run at a time (a cross-platform single-instance lock) —
> two would fight over the global hotkey.

### Where things are stored
Shared with the CLI app, outside the repo:
- `~/.config/wisper-free/state.json` — model + settings
- `~/.config/wisper-free/history.json` — transcript history (Dashboard)

## Build a double-clickable `Wisper Free.app`

```bash
./menubar/build_app.sh         # → dist/Wisper Free.app
```

This uses [PyInstaller](https://pyinstaller.org/) (`WisperFree.spec`). The bundle
is a menu-bar–only agent (`LSUIElement`, no Dock icon) and is **Apple-Silicon
only** because it embeds Apple MLX. It will be large (hundreds of MB) — normal
for an ML app.

### Start on login
Drag `Wisper Free.app` to `/Applications`, then **System Settings → General →
Login Items → +** and add it. After a restart it's in the menu bar and ready as
soon as you open your laptop.

## Build a `WisperFree.exe` (Windows)

In a Windows venv with `menubar/requirements.txt` installed, from the project
root:

```powershell
.\.venv\Scripts\pyinstaller menubar\WisperFree-win.spec --noconfirm
```

Produces `dist\WisperFree\WisperFree.exe` — a windowed (no console) tray app
embedding faster-whisper, so it runs on any x64 Windows. (Drop a
`assets\WisperFree.ico` in place before building to set the exe icon.)

**Start on login (Windows):** handled in-app — onboarding/Settings offer a
"start at login" toggle that writes a per-user `HKCU\…\Run` registry entry
pointing at the built `.exe` (see [`loginitem.py`](loginitem.py)).

## Direct distribution (not the Mac App Store)

The Mac App Store can't host this — sandboxing forbids global hotkeys and pasting
into other apps. Distribute the `.app`/`.dmg` directly instead:

1. **Apple Developer Program** ($99/yr) → get a *Developer ID Application* cert.
2. **Sign**:
   ```bash
   SIGN_ID="Developer ID Application: Your Name (TEAMID)" ./menubar/build_app.sh
   ```
3. **Notarize** (one-time keychain profile: `xcrun notarytool store-credentials NOTARY`):
   ```bash
   ditto -c -k --keepParent dist/Wisper Free.app Wisper Free.zip
   xcrun notarytool submit Wisper Free.zip --keychain-profile NOTARY --wait
   xcrun stapler staple dist/Wisper Free.app
   ```
4. Package a **`.dmg`** (e.g. with `create-dmg`) and host it for download.

`landing.html` in this folder is a ready-to-host marketing/download page —
point its "Download for macOS" button at your `.dmg`.

## Notes / limitations
- **Logout** is a local-only reset (clears saved preferences; keeps history).
  Accounts/cloud sync aren't part of this build — it's a placeholder for a future
  hosted version.
- Dashboard/Settings open in your default browser via a tiny **localhost-only**
  web server started inside the app (bound to `127.0.0.1`, ephemeral port — never
  reachable off your machine).
- **Media auto-pause** (pause Spotify/video while dictating) is macOS-only; on
  Windows/Linux it's a no-op (dictation records over any playing audio).
- iOS/Android aren't supported (mobile needs a different app shell entirely).
