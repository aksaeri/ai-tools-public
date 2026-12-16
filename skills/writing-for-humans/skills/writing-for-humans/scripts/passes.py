"""Record that a piece of text had its writing-for-humans pass, and check text against those records.

A pass is stored as the set of overlapping 8-word runs in the text, so the check survives
re-wrapping, stripped markdown, dropped link targets and small edits, but a different piece
doesn't match. Records live in one local file ($WFH_STATE, default
~/.local/state/writing-for-humans/passes.jsonl) and count for 30 days.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

LEVELS = {"quick": 1, "standard": 2, "deep": 3, "exempt": 99}
K = 8
MAX_AGE_DAYS = 30
PRUNE_BYTES = 5 * 1024 * 1024

_URL = re.compile(r"\]\([^)]*\)|<https?://[^>]*>|https?://\S+")
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")


def default_store() -> Path:
    return Path(os.environ.get("WFH_STATE") or Path.home() / ".local" / "state" / "writing-for-humans" / "passes.jsonl")


def prose(text: str, html: bool = False) -> str:
    if html:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import scan  # the scanner's HTML reader keeps only what a reader sees
        return "\n\n".join(b.text for b in scan.parse_html_blocks(text) if b.kind != "code")
    return text


def tokens(text: str, html: bool = False) -> list[str]:
    t = prose(text, html).replace("’", "'").replace("‘", "'").lower()
    return _WORD.findall(_URL.sub("]", t))


def shingles(text: str, html: bool = False) -> set[str]:
    w = tokens(text, html)
    if not w:
        return set()
    k = min(K, len(w))
    return {hashlib.blake2b(" ".join(w[i:i + k]).encode(), digest_size=5).hexdigest()
            for i in range(len(w) - k + 1)}


def _level(level: str) -> str:
    lv = (level or "").strip().lower()
    if lv not in LEVELS:
        raise ValueError(f"level must be one of {', '.join(LEVELS)}, not {level!r}")
    return lv


def record(text: str, level: str, store: Path | None = None, html: bool = False,
           reader: str = "", files: list[str] | None = None, note: str = "",
           now: float | None = None) -> dict:
    lv = _level(level)
    store = Path(store or default_store())
    store.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": now if now is not None else time.time(), "level": lv, "reader": reader,
             "files": files or [], "note": note, "words": len(tokens(text, html)),
             "session": os.environ.get("CLAUDE_SESSION_ID", ""),
             "shingles": sorted(shingles(text, html))}
    with open(store, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    _prune(store)
    return entry


def _entries(store: Path, now: float):
    try:
        fh = open(store, encoding="utf-8")
    except OSError:
        return
    with fh:
        for line in fh:
            try:
                e = json.loads(line)
                if now - float(e["ts"]) <= MAX_AGE_DAYS * 86400 and e["level"] in LEVELS:
                    yield e
            except (ValueError, KeyError, TypeError):
                continue


def _prune(store: Path) -> None:
    """Drop expired records once the file is big. Best effort; never raises."""
    try:
        if store.stat().st_size < PRUNE_BYTES:
            return
        keep = list(_entries(store, time.time()))
        tmp = store.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(e) + "\n" for e in keep), encoding="utf-8")
        tmp.replace(store)
    except OSError:
        pass


def coverage(text: str, level: str, store: Path | None = None, html: bool = False,
             now: float | None = None) -> float:
    """Share of the text's 8-word runs found in recorded passes at `level` or above."""
    need = LEVELS[_level(level)]
    mine = shingles(text, html)
    if not mine:
        return 0.0
    seen: set[str] = set()
    for e in _entries(Path(store or default_store()), now if now is not None else time.time()):
        if LEVELS[e["level"]] >= need:
            seen.update(mine.intersection(e.get("shingles", ())))
    return len(seen) / len(mine)


def best_level(text: str, store: Path | None = None, html: bool = False,
               threshold: float = 0.7, now: float | None = None) -> str | None:
    """The highest level at which the text is covered, or None."""
    for lv in sorted(LEVELS, key=LEVELS.get, reverse=True):
        if coverage(text, lv, store, html, now) >= threshold:
            return lv
    return None
