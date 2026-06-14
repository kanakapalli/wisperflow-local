#!/bin/bash
# Remove the login auto-start LaunchAgent installed by install-autostart.sh.
LABEL="com.wisperflow.dictation"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "✓ Auto-start removed."
