"""Optional text cleanup via a local LLM (Ollama).

Removes filler words, fixes punctuation/capitalisation, and tidies the raw
transcript — all on-device. If Ollama isn't running or the feature is off,
the raw transcript is returned unchanged so dictation never breaks.
"""
from __future__ import annotations

SYSTEM_PROMPT = (
    "You clean up dictated speech-to-text transcripts. "
    "Fix punctuation, capitalisation, and obvious transcription errors. "
    "Remove filler words (um, uh, like, you know). "
    "Do NOT add new content, do NOT answer questions in the text, do NOT "
    "add quotes or commentary. Return ONLY the cleaned text."
)


class Cleaner:
    def __init__(self, model: str, host: str, enabled: bool):
        self.model = model
        self.host = host
        self.enabled = enabled
        self._client = None
        if enabled:
            try:
                import ollama  # imported lazily so the dep is optional

                self._client = ollama.Client(host=host)
            except Exception as exc:  # pragma: no cover
                print(f"[cleanup] disabled (ollama unavailable): {exc}", flush=True)
                self.enabled = False

    def warmup(self) -> None:
        """Load the model into memory with a tiny request so the first real
        cleanup isn't slowed by a cold load. Best-effort: stays quiet on any
        issue (e.g. model not pulled) so dictation still works without it."""
        if not self.enabled or self._client is None:
            return
        try:
            self._client.chat(
                model=self.model,
                messages=[{"role": "user", "content": "ok"}],
                options={"temperature": 0.0, "num_predict": 1},
            )
        except Exception as exc:  # pragma: no cover - best effort
            print(
                f"[cleanup] '{self.model}' not ready ({exc}); "
                "continuing without cleanup.",
                flush=True,
            )
            self.enabled = False

    def clean(self, text: str) -> str:
        if not self.enabled or not text.strip() or self._client is None:
            return text
        try:
            resp = self._client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                options={"temperature": 0.0},
            )
            cleaned = (resp.get("message", {}).get("content") or "").strip()
            return cleaned or text
        except Exception as exc:  # pragma: no cover
            print(f"[cleanup] failed, using raw text: {exc}", flush=True)
            return text
