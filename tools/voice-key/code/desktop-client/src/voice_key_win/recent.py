"""The last few dictations, kept on this Mac for the menu's Recent ▸ list.

Asked for on 3 Dec 2026 (Mac first, Windows on 4 Dec), after a paste was lost when something else took
the clipboard. The app kept no copy, and it had to be recovered from the
server. Only the pasted (cleaned) text is kept, in Application Support,
never audio, in the app's home folder (Application Support on the Mac,
%APPDATA% on Windows). On the Mac, dictations made in private (on-device)
mode are kept too, since this file never leaves the machine either.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

KEEP = 5
MAX_CHARS = 20_000          # per dictation: a 10-minute dictation is ~9,000


class RecentStore:
    def __init__(self, path: Path, keep: int = KEEP):
        self.path = Path(path)
        self.keep = keep

    def items(self) -> list[dict]:
        """Newest first: [{"at": epoch seconds, "text": str}]."""
        try:
            rows = json.loads(self.path.read_text())
            return [r for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)][: self.keep]
        except Exception:
            return []

    def add(self, text: str, at: float | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        rows = [{"at": at if at is not None else time.time(), "text": text[:MAX_CHARS]}] + self.items()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows[: self.keep], ensure_ascii=False))
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass


def label(item: dict, width: int = 44) -> str:
    """'14:32 · First words of the dictation…' for a menu item."""
    when = time.strftime("%H:%M", time.localtime(item["at"]))
    first = " ".join(item["text"].split())
    if len(first) > width:
        first = first[: width - 1].rstrip() + "…"
    return f"{when} · {first}"

__all__ = ["RecentStore", "label", "KEEP", "MAX_CHARS"]
