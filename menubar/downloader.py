"""Background Whisper-model download with progress, for the onboarding UI.

``snapshot_download`` blocks and doesn't hand back a tidy percentage, so we run
it on a worker thread and, alongside it, a monitor thread that measures the
model's folder in the Hugging Face hub cache against the repo's total size
(fetched once from the Hub API). The onboarding page polls :func:`status` to
draw a progress bar and only shows the success screen once ``status == "done"``.

State is module-level (one download at a time) — exactly what onboarding needs.
"""
from __future__ import annotations

import os
import threading

from huggingface_hub import snapshot_download

try:  # model size lookup is best-effort; download still works without it
    from huggingface_hub import HfApi
except Exception:  # pragma: no cover
    HfApi = None

_HUB_CACHE = os.path.expanduser("~/.cache/huggingface/hub")

_lock = threading.Lock()
_gen = 0  # bumped on every start(); stale worker/monitor threads stop on mismatch
_state: dict = {
    "repo": "",
    "status": "idle",   # idle | downloading | done | error
    "downloaded": 0,    # bytes on disk so far
    "total": 0,         # total bytes (0 = unknown -> indeterminate bar)
    "error": "",
    "path": "",
}


def _set_if_current(gen: int, **kw) -> bool:
    """Update the shared state only if ``gen`` is still the active download.

    Returns False once a newer ``start()`` has superseded this one, which is the
    signal for the stale worker/monitor to stop writing (and bail). This is what
    prevents two in-flight downloads from fighting over the progress numbers."""
    with _lock:
        if gen != _gen:
            return False
        _state.update(kw)
        return True


def status() -> dict:
    """Snapshot of the current download plus a derived ``percent``.

    ``percent`` is -1 when the total size is unknown (show an indeterminate bar)
    and capped at 99 while downloading so it only reads 100 once truly done."""
    with _lock:
        s = dict(_state)
    if s["status"] == "done":
        s["percent"] = 100
    elif s["total"] > 0:
        s["percent"] = min(99, int(s["downloaded"] * 100 / s["total"]))
    else:
        s["percent"] = -1
    return s


def _cache_dir(repo: str) -> str:
    return os.path.join(_HUB_CACHE, "models--" + repo.replace("/", "--"))


def _dir_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _total_size(repo: str) -> int:
    if HfApi is None:
        return 0
    try:
        info = HfApi().model_info(repo, files_metadata=True)
        return sum((sib.size or 0) for sib in (info.siblings or []))
    except Exception:
        return 0


def start(repo: str) -> None:
    """Begin (or resume tracking) the download of ``repo`` on a worker thread.

    No-op if that repo is already downloading or finished."""
    repo = (repo or "").strip()
    if not repo:
        return
    global _gen
    with _lock:
        if _state["repo"] == repo and _state["status"] in ("downloading", "done"):
            return
        # A new (different) download supersedes any in-flight one: bump the
        # generation so the previous worker/monitor stop updating the state.
        _gen += 1
        gen = _gen
        _state.update(repo=repo, status="downloading", downloaded=0,
                      total=0, error="", path="")
    threading.Thread(target=_run, args=(repo, gen), daemon=True).start()


def _run(repo: str, gen: int) -> None:
    # Already fully cached? Then there's nothing to download.
    try:
        path = snapshot_download(repo, local_files_only=True)
        _set_if_current(gen, status="done", path=path, total=1, downloaded=1)
        return
    except Exception:
        pass

    # Bail early if a newer download already took over while we were probing.
    if not _set_if_current(gen, total=_total_size(repo)):
        return

    stop = threading.Event()

    def _monitor():
        cache = _cache_dir(repo)
        while not stop.is_set():
            # Stop the moment this download is no longer the active one, so two
            # monitors can't take turns clobbering `downloaded`.
            if not _set_if_current(gen, downloaded=_dir_size(cache)):
                return
            stop.wait(0.5)

    monitor = threading.Thread(target=_monitor, daemon=True)
    monitor.start()
    try:
        path = snapshot_download(repo)
        _set_if_current(gen, status="done", path=path)
    except Exception as exc:  # pragma: no cover - network/HF errors
        _set_if_current(gen, status="error", error=str(exc))
    finally:
        stop.set()
