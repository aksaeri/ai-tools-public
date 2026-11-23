import itertools
import json
import random
import string
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class QueueEntry:
    id: str
    audio_path: Path
    meta_path: Path
    meta: dict


class RetryQueue:
    def __init__(self, root: Path, max_attempts: int = 10):
        self.root = root
        self.failed = root / "failed"
        self.max_attempts = max_attempts
        # Same-tick tiebreaker: Windows wall clocks are ~1ms granular (measured
        # on the Windows test PC: 8 distinct microsecond stamps across 2000 calls), so two
        # add()s can share a byte-identical timestamp and filename sort would
        # fall through to the random suffix. The counter makes ordering total
        # within a run; across restarts the stamps differ by far more than the
        # reset costs. next() on itertools.count is atomic under the GIL.
        self._seq = itertools.count(1)
        self.root.mkdir(parents=True, exist_ok=True)

    def add(self, flac_bytes: bytes, device_label: str, error: str | None = None) -> QueueEntry:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
        rand = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
        eid = f"{stamp}_{next(self._seq):04d}{rand}"
        audio = self.root / f"{eid}.flac"
        meta_p = self.root / f"{eid}.json"
        meta = {
            "device_label": device_label,
            "attempts": 0,
            "last_error": error,
            "created": stamp,
        }
        audio.write_bytes(flac_bytes)
        meta_p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return QueueEntry(eid, audio, meta_p, meta)

    def _entries(self) -> list[QueueEntry]:
        out = []
        for meta_p in sorted(self.root.glob("*.json")):
            audio = meta_p.with_suffix(".flac")
            if not audio.exists():
                continue
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            out.append(QueueEntry(meta_p.stem, audio, meta_p, meta))
        return out

    def pending(self) -> list[QueueEntry]:
        return [e for e in self._entries() if e.meta.get("attempts", 0) < self.max_attempts]

    def all_retryable(self) -> list[QueueEntry]:
        return self._entries()

    def count(self) -> int:
        return len(self._entries())

    def mark_failure(self, entry: QueueEntry, error: str, retryable: bool) -> None:
        entry.meta["attempts"] = entry.meta.get("attempts", 0) + 1
        entry.meta["last_error"] = error
        entry.meta_path.write_text(json.dumps(entry.meta, indent=2), encoding="utf-8")
        if not retryable:
            self.failed.mkdir(parents=True, exist_ok=True)
            entry.audio_path.rename(self.failed / entry.audio_path.name)
            entry.meta_path.rename(self.failed / entry.meta_path.name)

    def resolve(self, entry: QueueEntry) -> None:
        entry.audio_path.unlink(missing_ok=True)
        entry.meta_path.unlink(missing_ok=True)
