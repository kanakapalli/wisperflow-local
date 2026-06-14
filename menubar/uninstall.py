"""Self-uninstall — remove everything Wisper Free placed on this Mac.

What this covers (the same things the menu-bar / CLI installers create):
  • the macOS **Login Item** (``loginitem.py``)
  • the legacy **LaunchAgent** autostart plist (CLI ``install-autostart.sh``)
  • **user data** in ``~/.config/wisper-free`` (state, history, lock)
  • optionally the cached **Whisper models** in the Hugging Face hub cache
  • the **Wisper Free.app** bundle itself, when running as a built app

A running app can't reliably delete its own ``.app`` bundle (the files are in
use), so removal happens in two phases:

1. *In-process* we undo the things that need the live app — currently the Login
   Item, which is managed through System Events while we're still running.
2. We then write a tiny **detached** shell script that waits a beat for the HTTP
   response to flush, terminates this process, and only then deletes the bundle
   and remaining data before removing itself. It's launched in its own session
   (``start_new_session``) so it outlives the app it's deleting.

In dev mode (``python -m menubar.menu_app``) there is no ``.app`` bundle, so the
bundle-deletion step is simply skipped.
"""
from __future__ import annotations

import glob
import os
import shlex
import subprocess
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import loginitem  # noqa: E402

CONFIG_DIR = os.path.expanduser("~/.config/wisper-free")
LAUNCH_AGENT = os.path.expanduser(
    "~/Library/LaunchAgents/com.wisperfree.dictation.plist"
)
HF_CACHE_GLOB = os.path.expanduser(
    "~/.cache/huggingface/hub/models--mlx-community--whisper-*"
)


def plan(include_models: bool = False) -> list[str]:
    """Human-readable list of what an uninstall would remove right now."""
    items: list[str] = []
    try:
        if loginitem.is_enabled():
            items.append("Login Item (Open at login)")
    except Exception:
        pass
    if os.path.exists(LAUNCH_AGENT):
        items.append("Auto-start LaunchAgent")
    if os.path.isdir(CONFIG_DIR):
        items.append("Settings & transcript history")
    app = loginitem.app_path()
    if app:
        items.append(f"App bundle ({app})")
    if include_models:
        models = glob.glob(HF_CACHE_GLOB)
        if models:
            items.append(f"Downloaded Whisper models ({len(models)})")
    return items


def perform(include_models: bool = False) -> dict:
    """Run the uninstall. Returns a summary dict; the app process is terminated
    shortly afterwards by the detached cleanup script."""
    removed: list[str] = []

    # Phase 1 — things that need the live app (Login Item via System Events).
    try:
        if loginitem.is_enabled() and loginitem.disable():
            removed.append("Login Item")
    except Exception:
        pass

    app = loginitem.app_path()

    # Phase 2 — detached script: wait, kill us, then delete bundle + data.
    rm_targets = [LAUNCH_AGENT, CONFIG_DIR]
    if include_models:
        rm_targets.extend(glob.glob(HF_CACHE_GLOB))
    if app:
        rm_targets.append(app)

    pid = os.getpid()
    lines = [
        "#!/bin/bash",
        "# Wisper Free self-uninstall — auto-generated, deletes itself when done.",
        "sleep 1",  # let the HTTP response flush and the browser render
        f"/bin/launchctl unload {shlex.quote(LAUNCH_AGENT)} 2>/dev/null",
        f"kill {pid} 2>/dev/null",
        f"for i in $(seq 1 50); do kill -0 {pid} 2>/dev/null || break; sleep 0.2; done",
        f"kill -9 {pid} 2>/dev/null",
    ]
    lines += [f"/bin/rm -rf {shlex.quote(t)}" for t in rm_targets]
    lines.append('/bin/rm -f "$0"')
    script = "\n".join(lines) + "\n"

    fd, path = tempfile.mkstemp(prefix="wisperfree-uninstall-", suffix=".sh")
    with os.fdopen(fd, "w") as f:
        f.write(script)
    os.chmod(path, 0o755)

    subprocess.Popen(
        ["/bin/bash", path],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # outlive the app we're about to kill
    )

    removed.extend(t for t in rm_targets if t)
    return {"ok": True, "removed": removed}
