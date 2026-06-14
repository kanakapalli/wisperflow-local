#!/bin/bash
# Launcher used by the login auto-start (and handy to run by hand).
# Reuses the model + cleanup choice you last picked (saved in
# ~/.config/wisperflow-local/state.json), so it starts with no prompt.
#
# Pass extra args through, e.g.  ./run.sh --pick   to re-choose the model.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1
exec ./.venv/bin/python app.py --no-pick "$@"
