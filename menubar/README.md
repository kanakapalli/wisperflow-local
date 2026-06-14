# Wisper Free — menu-bar app (Tier 1)

A macOS **menu-bar** front-end for the local dictation tool. It reuses the
existing CLI modules (`recorder`, `transcriber`, `cleanup`, `inject`, …) without
modifying any of them — everything new lives in this `menubar/` folder.

A 🎙️ icon sits in the menu bar. Clicking it shows:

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

From the project root, with the venv set up (see the top-level README):

```bash
pip install -r requirements.txt -r menubar/requirements.txt
python -m menubar.menu_app
```

Grant **Microphone** and **Accessibility** when prompted (Accessibility is
required for the global hotkey + auto-paste). The hotkey defaults to Right
Option (`alt_r`) and is changeable in Settings.

> The menu-bar app and the CLI app (`python app.py`) share one lock file, so only
> one can run at a time — they'd otherwise both grab the hotkey.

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
- Windows/iOS/Android need a different engine (MLX is Apple-only); see the
  cross-platform notes in the project root.
