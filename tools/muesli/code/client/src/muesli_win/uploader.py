"""Drain recorded sessions to muesli-server from disk, so a restart, a crash
or a dropped network never loses audio: chunks are deleted only after the
server has accepted finish. Then poll status until the transcript is ready."""
import shutil
import threading
import time
from pathlib import Path

import httpx
import soundfile as sf

from .chunker import recover_parts
from .session import Session, load_or_set_aside

BACKOFF_S = (2, 5, 15, 30, 60)
TRACKS = ("mic", "call")
TERMINAL = ("filed", "failed", "discarded")


class Uploader:
    def __init__(self, root: Path, api, logger, *, dry_run: bool = False, poll_s: float = 30.0,
                 clock=time.monotonic, on_ready=None, on_failed=None, on_change=None, local_api=None):
        self.root = Path(root)
        self.api = api                  # the home server; None in local-only mode
        self.local_api = local_api      # the Mac's own server: the only place a "local" session may go
        self.logger = logger
        self.dry_run = dry_run
        self.poll_s = poll_s
        self.clock = clock
        self.on_ready = on_ready or (lambda *a: None)
        self.on_failed = on_failed or (lambda *a: None)
        self.on_change = on_change or (lambda: None)
        self.healthy = True
        self._fails = 0
        self._next_try = 0.0
        self._next_poll: dict[str, float] = {}
        self._skipped: set[str] = set()
        self._lock = threading.Lock()

    # -- disk ---------------------------------------------------------------
    def _session_dirs(self) -> list[Path]:
        if not self.root.exists():
            return []
        return sorted(p for p in self.root.iterdir() if (p / "session.json").exists())

    def _sessions(self) -> list[Session]:
        return [s for s in (load_or_set_aside(d, self.logger) for d in self._session_dirs()) if s is not None]

    def _live_sessions(self) -> list[Session]:
        """Sessions recorded with --dry-run are never sent, finished or deleted."""
        out = []
        for s in self._sessions():
            if s.local.get("discarded"):
                continue
            if not s.local.get("dry_run"):
                out.append(s)
            elif s.id not in self._skipped:
                self._skipped.add(s.id)
                self.logger.info("session %s was recorded in a dry run; not uploading it", s.id)
        return out

    @staticmethod
    def _complete(s: Session) -> dict[str, list[Path]]:
        out = {}
        for track in TRACKS:
            out[track] = [f for f in sorted((s.dir / track).glob("*.flac"))
                          if f.with_suffix(".jsonl").exists()]
        return out

    def pending_seconds(self) -> float:
        total = 0.0
        for s in self._live_sessions():
            if s.local.get("finished"):
                continue
            sent = set(s.local.get("sent", []))
            for f in self._complete(s)["mic"]:
                if f"mic/{f.name}" not in sent:
                    total += sf.info(str(f)).duration
        return total

    def sessions(self) -> list[dict]:
        """Every call on disk, oldest first, as the tray menu needs them. A dry
        run is not a call: it never gets a status, so as the newest folder it
        hid a real call's failure line (the Windows laptop T4)."""
        return [{"id": s.id, "status": s.local.get("status"), "title": s.local.get("title"),
                 "review_url": s.local.get("review_url"), "error": s.local.get("error"),
                 "finished": s.local.get("finished"), "stopped": s.local.get("stopped")}
                for s in self._sessions() if not s.local.get("dry_run") and not s.local.get("discarded")]

    def last_session(self) -> dict | None:
        sessions = self.sessions()
        return sessions[-1] if sessions else None

    # -- one pass -----------------------------------------------------------
    def step(self) -> None:
        if self.dry_run:
            return
        with self._lock:
            now = self.clock()
            if now < self._next_try:
                return
            try:
                self._discard_thrown_away()
                for s in self._live_sessions():
                    try:
                        self._sync(s, now)
                    except httpx.HTTPError as err:
                        if not s.manifest.get("local"):
                            raise
                        # the Mac's own server is down: that session waits; the server uploads carry on
                        self.logger.info("session %s: local server unreachable (%s); waiting", s.id, err)
                    except FileNotFoundError as err:
                        if not (s.dir / "session.json").exists() or s.local.get("discarded"):
                            # discarded while this pass was reading it: the folder went away under us
                            self.logger.info("session %s was discarded during upload; skipped", s.id)
                        else:
                            self.logger.exception("session %s: upload failed; trying the others", s.id)
                    except Exception:
                        self.logger.exception("session %s: upload failed; trying the others", s.id)
                self._fails, self.healthy = 0, True
            except httpx.HTTPError as err:
                self._fails += 1
                self.healthy = False
                self._next_try = now + BACKOFF_S[min(self._fails, len(BACKOFF_S)) - 1]
                self.logger.info("upload paused (%s); retry in %ss", err, self._next_try - now)
        self.on_change()

    def _api(self, s: Session):
        """Where this session goes. A session kept on the Mac never goes to the configured
        server: with no local server it waits on disk (None)."""
        if s.manifest.get("local"):
            if self.local_api is None and s.id not in self._skipped:
                self._skipped.add(s.id)
                self.logger.warning("session %s is kept on this machine but there's no local server; waiting", s.id)
            return self.local_api
        if self.api is None and s.id not in self._skipped:     # local only: there is no home server
            self._skipped.add(s.id)
            self.logger.warning("session %s was recorded for a home server, but there's none (local only); "
                                "waiting", s.id)
        return self.api

    def _discard_thrown_away(self) -> None:
        """Recordings discarded in the window: delete whatever reached the server,
        then the folder. The app deleted the audio already; a discarded session is
        never stopped, so nothing here ever finishes it."""
        for s in self._sessions():
            if not s.local.get("discarded"):
                continue
            api = self._api(s)
            if api is None:
                shutil.rmtree(s.dir, ignore_errors=True)    # nothing of it ever left this machine
                continue
            try:
                code = api.discard(s.id)
            except httpx.HTTPError as err:
                if not s.manifest.get("local"):
                    raise
                self.logger.info("discard %s: local server unreachable (%s); later", s.id, err)
                continue          # an HTTPError waits for the next try like any upload
            if code == 409:
                self.logger.error("server already finished discarded session %s; deleting it here only", s.id)
            elif code not in (200, 404):
                self.logger.warning("discard %s rejected: HTTP %s", s.id, code)
                continue
            shutil.rmtree(s.dir, ignore_errors=True)
            self.logger.info("discarded session %s deleted", s.id)

    def _sync(self, s: Session, now: float) -> None:
        api = self._api(s)
        if api is None:
            return
        if s.local.get("finished"):
            self._poll(s, now)
            return
        version = s.local.get("manifest_version", 0)
        if s.local.get("manifest_sent", 0) < version:
            code = api.put_manifest(s.id, s.manifest)
            if code in (200, 409):          # 409: server is past receiving; nothing more to tell it
                s.local.update(manifest_sent=version)
            else:
                self.logger.warning("manifest %s rejected: HTTP %s", s.id, code)
                return
        if s.local.get("stopped"):            # so no chunker is writing: finish what a failed close left open
            for track in TRACKS:
                recover_parts(s.dir / track, self.logger)
        sent = set(s.local.get("sent", []))
        complete = self._complete(s)
        for track in TRACKS:
            for flac in complete[track]:
                for f in (flac, flac.with_suffix(".jsonl")):
                    rel = f"{track}/{f.name}"
                    if rel in sent:
                        continue
                    code = api.put_chunk(s.id, track, f.name, f.read_bytes())
                    if code == 404:          # server has no manifest for this session
                        s.local.update(manifest_sent=0)
                        return
                    if code == 409:
                        self.logger.error("server holds different bytes for %s %s; skipping", s.id, rel)
                    elif code not in (200, 201):
                        self.logger.warning("chunk %s %s rejected: HTTP %s", s.id, rel, code)
                        return
                    sent.add(rel)
                    s.local.update(sent=sorted(sent))
        if not s.local.get("stopped"):
            return
        code, body = api.finish(s.id, {t: len(complete[t]) for t in TRACKS})
        if code in (200, 202):
            s.local.update(finished=True, status=body.get("status", "queued"))
            for track in TRACKS:
                shutil.rmtree(s.dir / track, ignore_errors=True)
            self.logger.info("session %s finished (%s)", s.id, body.get("status"))
        elif code == 409 and isinstance(body.get("missing"), list):
            self.logger.warning("server missing %s for %s; re-uploading", body["missing"], s.id)
            s.local.update(sent=sorted(sent - set(body["missing"])))
        else:
            self.logger.warning("finish %s rejected: HTTP %s %s", s.id, code, body)

    def _poll(self, s: Session, now: float) -> None:
        if s.local.get("status") in TERMINAL or now < self._next_poll.get(s.id, 0.0):
            return
        self._next_poll[s.id] = now + self.poll_s
        st = self._api(s).status(s.id)
        status = st.get("status")
        s.local.update(status=status, title=st.get("title"), review_url=st.get("review_url"),
                       error=st.get("error"), duration_s=st.get("duration_s"))
        if status == "review_open" and not s.local.get("notified_ready"):
            s.local.update(notified_ready=True)
            self.on_ready(s.id, st.get("title"), st.get("review_url"))
        elif status == "failed":
            self.on_failed(s.id, st.get("error"))
        elif status in ("filed", "discarded"):    # discarded: thrown away on the review page
            shutil.rmtree(s.dir, ignore_errors=True)

    def run(self, stop: threading.Event, interval: float = 2.0) -> None:
        while not stop.wait(interval):
            try:
                self.step()
            except Exception:
                self.logger.exception("upload step failed")
