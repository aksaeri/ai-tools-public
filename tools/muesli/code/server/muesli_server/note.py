"""Render the meeting note (markdown with frontmatter, the format the note-enrichment tool reads)
and file it atomically."""
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .merge import _ts

_BAD = re.compile(r'[\\/:*?"<>|]')  # whitespace (incl. newlines) is collapsed to one space below


@dataclass
class NoteTurn:
    name: str
    start_ms: int
    text: str


def render_note(*, title, started_at: datetime, duration_s, turns, audio_url=None, source="muesli") -> str:
    """audio_url None leaves the line out (local mode: the session id in it opens the call's review
    page and audio, so it stays out of notes that may be synced or shared)."""
    fm = [
        "---",
        f"title: {json.dumps(title, ensure_ascii=False)}",
        f"date: {started_at:%Y-%m-%d}",
        f"time: '{started_at:%H:%M}'",
        f"duration_minutes: {round(duration_s / 60)}",
        f"source: {source}",
        "recorded_by: me",
        *([f"audio_url: {audio_url}"] if audio_url else []),
        "---",
        "",
        f"# {title}",
        "",
        "## Transcript",
        "",
    ]
    body = [f"**{t.name}** _[{_ts(t.start_ms)}]_: {t.text}\n" for t in turns]
    return "\n".join(fm) + "\n" + "\n".join(body)


def safe_filename(title: str) -> str:
    t = _BAD.sub("-", title)
    t = re.sub(r"\s+", " ", t).strip().strip(".").strip()
    return t[:120].rstrip() or "Call"


def note_path(vault_dir: Path, started_at: datetime, title: str) -> Path:
    folder = Path(vault_dir) / "Meetings" / f"{started_at:%Y}" / f"{started_at:%m} - {started_at:%B}"
    return folder / f"{started_at:%Y-%m-%d} - {safe_filename(title)}.md"


def private_folder(path: Path) -> None:
    """Make a notes folder only this user can open (local mode keeps confidential calls). An
    existing folder is left as it is: its permissions are the user's choice."""
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.mkdir(mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)          # mkdir's mode is cut by the umask; this one isn't widened by it


def file_note(vault_dir: Path, started_at: datetime, title: str, text: str) -> Path:
    base = note_path(vault_dir, started_at, title)
    base.parent.mkdir(parents=True, exist_ok=True)
    path, k = base, 1
    while path.exists():
        k += 1
        path = base.with_name(f"{base.stem}_{k:02d}.md")
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path
