"""Entry point: ``python -m menubar``.

Dispatches to the right tray shell for the OS so we never import a
platform-only UI lib on the wrong platform (rumps on Windows / pystray on macOS):

  - macOS  → :mod:`menu_app`  (rumps menu-bar app)
  - else   → :mod:`tray_app`  (pystray system-tray app, Windows / Linux)

Both drive the same ``engine.DictationEngine``.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE.parent / "experiment"), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from backend import IS_MAC  # noqa: E402


def main() -> None:
    if IS_MAC:
        import menu_app

        menu_app.main()
    else:
        import tray_app

        tray_app.main()


if __name__ == "__main__":
    main()
