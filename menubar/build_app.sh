#!/usr/bin/env bash
# Build Wisper Free.app from the menu-bar front-end.
#
# Run from anywhere; it cd's to the project root. Output: dist/Wisper Free.app
#
#   ./menubar/build_app.sh
#
# Optional signing + notarization for direct distribution (see menubar/README.md):
#   SIGN_ID="Developer ID Application: Your Name (TEAMID)" ./menubar/build_app.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="./.venv/bin/python"
PYI="./.venv/bin/pyinstaller"

if [ ! -x "$PY" ]; then echo "✗ .venv not found — run setup first."; exit 1; fi
if [ ! -x "$PYI" ]; then
  echo "→ Installing pyinstaller into the venv…"
  "$PY" -m pip install "pyinstaller>=6.0"
fi

# Make sure rumps is present.
"$PY" -c "import rumps" 2>/dev/null || "$PY" -m pip install "rumps>=0.4.0"

echo "→ Building Wisper Free.app …"
rm -rf build "dist/WisperFree" "dist/Wisper Free.app"
"$PYI" menubar/WisperFree.spec --noconfirm

APP="dist/Wisper Free.app"
echo "✓ Built $APP"

# --- optional code signing (Developer ID) for direct distribution -----------
if [ -n "${SIGN_ID:-}" ]; then
  echo "→ Code-signing with: $SIGN_ID"
  codesign --deep --force --options runtime --timestamp \
    --sign "$SIGN_ID" "$APP"
  codesign --verify --deep --strict --verbose=2 "$APP"
  echo "✓ Signed. To notarize:"
  echo "    ditto -c -k --keepParent \"$APP\" WisperFree.zip"
  echo "    xcrun notarytool submit WisperFree.zip --keychain-profile NOTARY --wait"
  echo "    xcrun stapler staple \"$APP\""
else
  echo "ℹ Unsigned build. To run: right-click the .app → Open (first launch)."
  echo "  For distribution set SIGN_ID and see menubar/README.md."
fi
