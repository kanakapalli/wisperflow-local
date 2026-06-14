#!/bin/bash
# Double-clickable launcher (Finder opens .command files in Terminal).
# Also used by the login auto-start, which runs:  open -a Terminal this-file.
# Opening via `open` avoids the Automation/AppleEvents permission that the
# older `osascript ... tell Terminal to do script` approach silently failed on
# at login.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/run.sh"
