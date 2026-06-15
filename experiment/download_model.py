"""Pre-download the Whisper MLX model from Hugging Face.

The mlx-community Whisper repos are public, so this works with no token.
If you set up auth (recommended: `hf auth login`, or HF_TOKEN in
.env), it is used automatically for higher rate limits / gated repos.

Usage:
    python download_model.py                 # downloads CONFIG.whisper_model + partial
    python download_model.py <repo_id> ...   # download specific repos
"""
from __future__ import annotations

import sys

from huggingface_hub import snapshot_download, whoami

from config import CONFIG


def _report_auth() -> None:
    try:
        info = whoami(token=CONFIG.hf_token)
        print(f"🔐 Authenticated to Hugging Face as: {info.get('name')}")
    except Exception:
        print("🌐 No Hugging Face login found — downloading anonymously "
              "(fine for public mlx-community models).")


def download(repo_id: str) -> None:
    print(f"⬇️  Downloading {repo_id} …")
    path = snapshot_download(repo_id=repo_id, token=CONFIG.hf_token)
    print(f"   cached at {path}")


def main() -> None:
    _report_auth()
    repos = sys.argv[1:] or sorted({CONFIG.whisper_model, CONFIG.partial_model})
    for repo in repos:
        download(repo)
    print("✅ Done.")


if __name__ == "__main__":
    main()
