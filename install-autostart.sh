#!/bin/bash
# Install a macOS LaunchAgent that opens a Terminal window running the
# dictation app every time you log in. A *visible* Terminal is used on
# purpose: the hotkey/paste need Accessibility and the mic needs Microphone
# permission, and those are granted to Terminal.app — running inside it
# reuses those grants (and lets you see transcripts / press Esc to quit).
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="com.wisperflow.dictation"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

mkdir -p "$HOME/Library/LaunchAgents"
chmod +x "$DIR/start-dictation.command" "$DIR/run.sh"

# We launch Terminal with `open -a Terminal <file>.command` rather than
# `osascript ... tell Terminal to do script`. The osascript form sends an
# AppleEvent to Terminal, which macOS gates behind Automation permission —
# at login a faceless launchd process can't get that prompt answered, so it
# silently fails and no window appears. `open` goes through LaunchServices
# and needs no Automation permission. Logs go to /tmp for debugging.
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/open</string>
        <string>-a</string>
        <string>Terminal</string>
        <string>$DIR/start-dictation.command</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/tmp/wisperflow-autostart.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/wisperflow-autostart.log</string>
</dict>
</plist>
EOF

# Reload so repeated runs just update the definition.
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"

echo "✓ Auto-start installed: $PLIST"
echo "  It will open a Terminal running the dictation app at every login."
echo "  Test it now without rebooting:  launchctl start $LABEL"
echo "  Remove it later:                ./uninstall-autostart.sh"
