"""One recording on disk: the contract manifest (session.json), the client's
own bookkeeping (local.json), and the two track folders."""
import json
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from .chunker import recover_parts
from .ulid import new_ulid

TRACKS = ("mic", "call")


def iso_local(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    for attempt in range(5):               # antivirus/indexer can hold the target briefly on Windows
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


_LOCK = threading.RLock()


class LocalState:
    """local.json. The recording Session and the uploader each hold their own
    LocalState for the same file, on different threads, so nothing is cached:
    every get reads the file and every update is read-merge-write, all under
    one process-wide lock (which also keeps a read from racing os.replace,
    a sharing violation on Windows)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _read(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, key, default=None):
        with _LOCK:
            return self._read().get(key, default)

    def update(self, **kw) -> None:
        with _LOCK:
            d = self._read()
            d.update(kw)
            _atomic_write(self.path, d)

    def incr(self, key: str) -> int:
        with _LOCK:
            d = self._read()
            d[key] = d.get(key, 0) + 1
            _atomic_write(self.path, d)
            return d[key]


class Session:
    def __init__(self, dir: Path, manifest: dict):
        self.dir = Path(dir)
        self.id = manifest["id"]
        self.manifest = manifest
        self.local = LocalState(self.dir / "local.json")

    @classmethod
    def start(cls, root: Path, *, mic_device: str, call_device: str, t0: float,
              started_at: datetime, client_version: str, session_id: str | None = None,
              dry_run: bool = False, local: bool = False) -> "Session":
        sid = session_id or new_ulid()
        d = Path(root) / sid
        (d / "mic").mkdir(parents=True, exist_ok=True)   # the recorder may have created them already
        (d / "call").mkdir(exist_ok=True)
        m = {"id": sid, "client_version": client_version, "started_at": iso_local(started_at),
             "t0": t0, "mic_device": mic_device, "call_device": call_device,
             "device_changes": [], "pauses": [], "people": [], "stopped_at": None, "stop_reason": None}
        if local:
            m["local"] = True       # kept on the Mac: uploaded only to its own server (uploader.py)
        s = cls(d, m)
        # local.json before session.json: the uploader only looks at folders with a
        # session.json, so it never sees a dry-run session without its mark
        s.local.update(dry_run=dry_run, stopped=False, finished=False, manifest_version=0, manifest_sent=0, sent=[],
                       status=None, title=None, review_url=None, error=None, notified_ready=False,
                       duration_s=None)
        s.save()
        return s

    @classmethod
    def load(cls, dir: Path) -> "Session":
        m = json.loads((Path(dir) / "session.json").read_text(encoding="utf-8"))
        return cls(dir, m)

    def save(self) -> None:
        _atomic_write(self.dir / "session.json", self.manifest)
        self.local.incr("manifest_version")

    @property
    def paused(self) -> bool:
        p = self.manifest["pauses"]
        return bool(p) and p[-1]["end_t"] is None

    def pause(self, t: float) -> None:
        if not self.paused:
            self.manifest["pauses"].append({"start_t": t, "end_t": None})
            self.save()

    def resume(self, t: float) -> None:
        if self.paused:
            self.manifest["pauses"][-1]["end_t"] = t
            self.save()

    def add_person(self, id: str | None, name: str, t: float) -> None:
        self.manifest["people"].append({"id": id, "name": name, "added_t": t})
        self.save()

    def device_change(self, track: str, t: float, device: str) -> None:
        self.manifest["device_changes"].append({"track": track, "t": t, "device": device})
        self.save()

    def stop(self, reason: str, stopped_at: datetime, last_t: float | None = None) -> None:
        if self.paused:
            self.manifest["pauses"][-1]["end_t"] = last_t if last_t is not None else self.manifest["pauses"][-1]["start_t"]
        self.manifest["stopped_at"] = iso_local(stopped_at)
        self.manifest["stop_reason"] = reason
        self.local.update(stopped=True)
        self.save()


DAMAGED = "_damaged"


def load_or_set_aside(dir: Path, logger=None) -> Session | None:
    """Session.load, but a session.json that won't parse (a power cut can leave
    it empty or cut short) moves the folder to sessions/_damaged/ instead of
    stopping startup and every later upload. A read error (file briefly locked)
    just skips it this time."""
    dir = Path(dir)
    try:
        return Session.load(dir)
    except OSError as err:
        if logger:
            logger.warning("session %s unreadable this time (%s)", dir.name, err)
        return None
    except (ValueError, KeyError, TypeError) as err:
        dest = dir.parent / DAMAGED / dir.name
        n = 1
        while dest.exists():
            dest, n = dir.parent / DAMAGED / f"{dir.name}-{n}", n + 1
        try:
            dest.parent.mkdir(exist_ok=True)
            shutil.move(str(dir), str(dest))
        except OSError:                    # another thread moved it first
            return None
        if logger:
            logger.error("session %s has a damaged session.json (%r); moved to %s", dir.name, err, dest)
        return None


def recover_crashed(root: Path, now: datetime, logger=None) -> list[str]:
    """Close sessions a previous run left open: finish the chunks that were
    open (recover_parts), mark stop_reason crash. Called once at startup,
    before any recording starts."""
    out = []
    root = Path(root)
    if not root.exists():
        return out
    for d in sorted(p for p in root.iterdir() if (p / "session.json").exists()):
        s = load_or_set_aside(d, logger)
        if s is None or s.local.get("stopped") or s.local.get("discarded"):
            continue
        for track in TRACKS:
            recover_parts(d / track, logger)
        for part in d.rglob("*.part"):
            part.unlink(missing_ok=True)
        s.stop("crash", now)
        out.append(s.id)
    return out
