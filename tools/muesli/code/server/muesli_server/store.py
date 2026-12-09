"""Session directories: manifest, uploaded chunks, and pipeline state."""
import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
TRACKS = ("mic", "call")
EXTS = ("flac", "jsonl")


class BadRequest(Exception):
    pass


class NotFound(Exception):
    pass


class Conflict(Exception):
    def __init__(self, msg, payload=None):
        super().__init__(msg)
        self.payload = payload or {}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


class SessionStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()  # request threads and the worker share state.json

    def path(self, sid: str) -> Path:
        if not isinstance(sid, str) or not ID_RE.match(sid):
            raise BadRequest(f"bad session id {sid!r}")
        return self.root / sid

    def exists(self, sid: str) -> bool:
        return (self.path(sid) / "session.json").exists()

    def ids(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir() if ID_RE.match(p.name) and (p / "session.json").exists())

    # ----- manifest -----
    def write_manifest(self, sid: str, data: dict):
        d = self.path(sid)
        if not isinstance(data, dict) or data.get("id") != sid:
            raise BadRequest("manifest id must match the session id")
        fresh = not (d / "session.json").exists()
        atomic_write(d / "session.json", json.dumps(data, indent=2).encode())
        if fresh:
            self.update_state(sid, status="receiving")

    def manifest(self, sid: str) -> dict:
        p = self.path(sid) / "session.json"
        if not p.exists():
            raise NotFound(sid)
        return json.loads(p.read_text())

    # ----- chunks -----
    def _chunk_path(self, sid, track, n, ext) -> Path:
        if track not in TRACKS:
            raise BadRequest(f"bad track {track!r}")
        if ext not in EXTS:
            raise BadRequest(f"bad extension {ext!r}")
        if not isinstance(n, int) or n < 0 or n > 9999:
            raise BadRequest(f"bad chunk number {n!r}")
        return self.path(sid) / track / f"{n:04d}.{ext}"

    def put_chunk(self, sid, track, n, ext, body: bytes, sha_header):
        p = self._chunk_path(sid, track, n, ext)
        if not self.exists(sid):
            raise NotFound(sid)
        digest = hashlib.sha256(body).hexdigest()
        if not sha_header or sha_header.lower() != digest:
            raise BadRequest("X-Content-SHA256 missing or does not match the body")
        if p.exists():
            if hashlib.sha256(p.read_bytes()).hexdigest() == digest:
                return False, digest
            raise Conflict(f"{track}/{p.name} already stored with different bytes")
        atomic_write(p, body)
        return True, digest

    def missing(self, sid, counts: dict) -> list[str]:
        out = []
        for track in TRACKS:
            for n in range(int(counts.get(track, 0))):
                for ext in EXTS:
                    if not self._chunk_path(sid, track, n, ext).exists():
                        out.append(f"{track}/{n:04d}.{ext}")
        return out

    def chunks(self, sid, track) -> list[tuple[Path, Path]]:
        d = self.path(sid) / track
        if not d.exists():
            return []
        return [(f, f.with_suffix(".jsonl")) for f in sorted(d.glob("[0-9][0-9][0-9][0-9].flac"))]

    # ----- state -----
    def state(self, sid) -> dict:
        p = self.path(sid) / "state.json"
        return json.loads(p.read_text()) if p.exists() else {"status": None, "history": [], "steps": {}}

    def update_state(self, sid, **changes) -> dict:
        with self._lock:
            return self._update_state(sid, changes)

    def transition(self, sid, expect, new, **changes) -> bool:
        """Set status to `new` only if it is currently one of `expect` (compare-and-set)."""
        with self._lock:
            if self.state(sid).get("status") not in expect:
                return False
            self._update_state(sid, {**changes, "status": new})
            return True

    def _update_state(self, sid, changes) -> dict:
        st = self.state(sid)
        if "status" in changes and changes["status"] != st.get("status"):
            st.setdefault("history", []).append({"at": now_iso(), "status": changes["status"],
                                                 "note": changes.get("error")})
        st.update(changes)
        atomic_write(self.path(sid) / "state.json", json.dumps(st, indent=2).encode())
        return st
