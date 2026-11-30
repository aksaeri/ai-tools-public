import hashlib
import json
import logging
import re
import shutil
from datetime import datetime, timedelta, timezone

import httpx
import numpy as np

from muesli_win.api import Api
from muesli_win.chunker import TrackChunker
from muesli_win.session import Session, recover_crashed
from muesli_win.ulid import new_ulid
from muesli_win.tray import menu_calls
from muesli_win.uploader import Uploader

log = logging.getLogger("t")
T = datetime(2026, 10, 14, 8, 0, 0, tzinfo=timezone(timedelta(hours=11)))


class FakeServer:
    def __init__(self):
        self.manifests, self.chunks, self.finished = {}, {}, {}
        self.puts, self.status, self.attempts = [], {}, 0
        self.down, self.force_missing, self.manifest_409 = False, None, False
        self.manifest_puts = 0
        self.deleted = []

    def __call__(self, req):
        self.attempts += 1
        if self.down:
            raise httpx.ConnectError("down", request=req)
        path = req.url.path.removeprefix("/muesli")
        m = re.match(r"^/api/sessions/([0-9A-Z]{26})(?:/(.*))?$", path)
        sid, rest = m.group(1), m.group(2)
        if req.method == "PUT" and rest == "manifest":
            self.manifest_puts += 1
            if self.manifest_409:
                return httpx.Response(409, json={})
            self.manifests[sid] = json.loads(req.content)
            return httpx.Response(200, json={"ok": True})
        if req.method == "PUT" and rest.startswith("chunks/"):
            if sid not in self.manifests:
                return httpx.Response(404, json={})
            rel = rest.removeprefix("chunks/")
            sha = hashlib.sha256(req.content).hexdigest()
            if req.headers["X-Content-SHA256"] != sha:
                return httpx.Response(400, json={})
            self.puts.append(rel)
            store = self.chunks.setdefault(sid, {})
            code = 200 if store.get(rel) == sha else 201
            store[rel] = sha
            return httpx.Response(code, json={"sha256": sha})
        if req.method == "POST" and rest == "finish":
            counts = json.loads(req.content)["chunks"]
            if self.force_missing:
                miss, self.force_missing = self.force_missing, None
                for rel in miss:
                    self.chunks[sid].pop(rel, None)
                return httpx.Response(409, json={"missing": miss})
            self.finished[sid] = counts
            return httpx.Response(202, json={"status": "queued"})
        if req.method == "DELETE" and rest is None:
            self.deleted.append(sid)
            if sid not in self.manifests:
                return httpx.Response(404, json={})
            self.manifests.pop(sid)
            self.chunks.pop(sid, None)
            return httpx.Response(200, json={"deleted": True})
        if req.method == "GET" and rest is None:
            return httpx.Response(200, json=self.status.get(sid, {"status": "queued", "review_url": None,
                                                                 "title": None, "duration_s": None,
                                                                 "error": None, "auto_file_at": None}))
        return httpx.Response(500)


def make_session(root, n_mic=2, n_call=1, stop=True, sid=None):
    s = Session.start(root, mic_device="m", call_device="c", t0=0.0, started_at=T, client_version="0.1.0",
                      session_id=sid)
    for track, n in (("mic", n_mic), ("call", n_call)):
        c = TrackChunker(s.dir / track, chunk_seconds=0.1)
        for i in range(n):
            c.write(np.full(800, 100, np.int16), t=i * 0.1, rate=8000)
        c.close()
    if stop:
        s.stop("user", T)
    return s


def setup(tmp_path, srv=None, **kw):
    srv = srv or FakeServer()
    now = [0.0]
    api = Api("https://h.example/muesli", "muesli-win/0.1.0 test", transport=httpx.MockTransport(srv))
    events = {"ready": [], "failed": []}
    up = Uploader(tmp_path, api, log, clock=lambda: now[0],
                  on_ready=lambda *a: events["ready"].append(a),
                  on_failed=lambda *a: events["failed"].append(a), **kw)
    return srv, up, now, events, api


def test_uploads_manifest_and_complete_chunks_only(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    (s.dir / "mic" / "0002.flac.part").write_bytes(b"half")
    up.step()
    assert srv.manifests[s.id]["id"] == s.id
    assert sorted(srv.chunks[s.id]) == ["call/0000.flac", "call/0000.jsonl", "mic/0000.flac",
                                        "mic/0000.jsonl", "mic/0001.flac", "mic/0001.jsonl"]
    assert s.id not in srv.finished


def test_no_reupload_after_restart(tmp_path):
    srv, up, now, ev, api = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    up.step()
    n = len(srv.puts)
    Uploader(tmp_path, api, log, clock=lambda: 0.0).step()
    assert len(srv.puts) == n


def test_restart_resumes_from_disk(tmp_path):
    srv, up, now, ev, api = setup(tmp_path)
    srv.down = True
    s = make_session(tmp_path)
    up.step()
    assert up.healthy is False and s.id not in srv.finished
    srv.down = False
    up2 = Uploader(tmp_path, api, log, clock=lambda: 0.0)
    up2.step()
    assert srv.finished[s.id] == {"mic": 2, "call": 1}
    assert not list(s.dir.rglob("*.flac")) and not list(s.dir.rglob("*.jsonl"))
    assert Session.load(s.dir).local.get("finished") is True


def test_finish_409_reuploads_missing(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    srv.force_missing = ["mic/0001.flac"]
    s = make_session(tmp_path)
    up.step()
    assert s.id not in srv.finished
    up.step()
    assert srv.puts.count("mic/0001.flac") == 2
    assert srv.finished[s.id] == {"mic": 2, "call": 1}


def test_backoff_after_network_failure(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    srv.down = True
    make_session(tmp_path)
    up.step()
    assert srv.attempts == 1
    now[0] = 1.0
    up.step()
    assert srv.attempts == 1
    now[0] = 2.5
    up.step()
    assert srv.attempts == 2
    now[0] = 6.0
    up.step()
    assert srv.attempts == 2                  # second failure waits 5 s


def test_ready_notifies_once(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path)
    up.step()                                  # upload + finish
    url = f"https://h.example/muesli/review/{s.id}"
    srv.status[s.id] = {"status": "review_open", "review_url": url, "title": "Huddle with Petar",
                        "duration_s": 60.0, "error": None, "auto_file_at": "2026-10-14T09:30:00+11:00"}
    up.step()
    now[0] = 10
    up.step()
    now[0] = 31
    up.step()
    assert ev["ready"] == [(s.id, "Huddle with Petar", url)]
    assert up.last_session()["status"] == "review_open"


def test_failed_reported_once_and_polling_stops(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path)
    up.step()
    srv.status[s.id] = {"status": "failed", "review_url": None, "title": None, "duration_s": None,
                        "error": "Soniox down", "auto_file_at": None}
    up.step()
    a = srv.attempts
    now[0] = 100
    up.step()
    assert ev["failed"] == [(s.id, "Soniox down")]
    assert srv.attempts == a


def test_filed_removes_local_session(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path)
    up.step()
    srv.status[s.id] = {"status": "filed", "review_url": "u", "title": "t", "duration_s": 1.0,
                        "error": None, "auto_file_at": None}
    up.step()
    assert not s.dir.exists()


def test_manifest_409_counts_as_sent(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    up.step()
    srv.manifest_409 = True                    # server has moved past receiving
    s.add_person(None, "Rob", 5.0)
    up.step()
    up.step()
    assert srv.manifest_puts == 2              # one OK, one 409, then no retry loop


def test_chunk_404_resends_manifest(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    up.step()
    srv.manifests.clear()                      # server lost the session
    c = TrackChunker(s.dir / "call", chunk_seconds=0.1)
    c.count = 1
    c.write(np.full(800, 1, np.int16), t=5.0, rate=8000)
    c.close()
    up.step()                                  # 404 -> manifest marked unsent
    up.step()                                  # manifest, then the chunk
    assert s.id in srv.manifests and "call/0001.flac" in srv.chunks[s.id]


def test_dry_run_never_contacts_server(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path, dry_run=True)
    make_session(tmp_path)
    up.step()
    assert srv.attempts == 0


def test_pending_seconds(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    make_session(tmp_path, n_mic=2, stop=False)
    assert abs(up.pending_seconds() - 0.2) < 1e-6
    up.step()
    assert up.pending_seconds() == 0.0


def damage(root):
    """Two session folders whose session.json a power cut left empty or cut short."""
    empty, cut = root / "01AAAAAAAAAAAAAAAAAAAAAAAA", root / "01BBBBBBBBBBBBBBBBBBBBBBBB"
    for d in (empty, cut):
        (d / "mic").mkdir(parents=True)
    (empty / "session.json").write_bytes(b"")
    (cut / "session.json").write_text('{"id": "01BBBBBBBBBBBBBBBBBBBBBBBB", "client_ver')
    return empty, cut


def test_damaged_manifests_are_set_aside_at_startup_and_good_session_uploads(tmp_path):
    from muesli_win.session import recover_crashed
    srv, up, now, ev, _ = setup(tmp_path)
    empty, cut = damage(tmp_path)
    s = make_session(tmp_path, stop=False)          # left open by a crash
    assert recover_crashed(tmp_path, T, log) == [s.id]
    assert not empty.exists() and not cut.exists()
    assert sorted(p.name for p in (tmp_path / "_damaged").iterdir()) == [empty.name, cut.name]
    up.step()
    assert srv.finished[s.id] == {"mic": 2, "call": 1}


def test_uploader_sets_aside_damaged_manifest_and_carries_on(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    empty, cut = damage(tmp_path)
    s = make_session(tmp_path)
    up.step()
    assert srv.finished[s.id] == {"mic": 2, "call": 1}
    assert up.healthy and not empty.exists() and (tmp_path / "_damaged" / cut.name).is_dir()
    assert up.last_session()["id"] == s.id


def test_stopped_session_with_leftover_part_still_finishes(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path)
    (s.dir / "call" / "0001.flac.part").write_bytes(b"half")   # a chunker close that raised
    up.step()
    assert srv.finished[s.id] == {"mic": 2, "call": 1}
    assert not list(s.dir.rglob("*.part"))


def test_live_pass_skips_dry_run_sessions_entirely(tmp_path, caplog):
    srv, up, now, ev, _ = setup(tmp_path)
    dry = make_session(tmp_path)
    dry.local.update(dry_run=True)
    real = make_session(tmp_path)
    before = {p: p.read_bytes() for p in dry.dir.rglob("*") if p.is_file()}
    with caplog.at_level(logging.INFO, logger="t"):
        up.step()
        now[0] += 100
        up.step()
    assert set(srv.manifests) == {real.id} and set(srv.finished) == {real.id}
    assert not any(dry.id in str(p) for p in srv.puts) and dry.id not in srv.chunks
    assert {p: p.read_bytes() for p in dry.dir.rglob("*") if p.is_file()} == before
    assert sum(dry.id in r.getMessage() and "dry run" in r.getMessage() for r in caplog.records) == 1
    assert up.pending_seconds() == 0.0


def test_crashed_sessions_open_chunk_is_recovered_and_uploaded(tmp_path):
    live = tmp_path / "live"
    s = make_session(live, n_mic=1, n_call=1, stop=False)
    c = TrackChunker(s.dir / "mic", chunk_seconds=60)
    c.count = 1
    for i in range(3):
        c.write(np.full(80, 5, np.int16), t=1.0 + i * 0.01, rate=8000)
    root = tmp_path / "sessions"
    shutil.copytree(s.dir, root / s.id)        # the process was killed here
    c.close()
    assert recover_crashed(root, T) == [s.id]
    srv, up, now, ev, _ = setup(root)
    up.step()
    assert "mic/0001.flac" in srv.chunks[s.id] and "mic/0001.jsonl" in srv.chunks[s.id]
    assert srv.finished[s.id] == {"mic": 2, "call": 1}


def test_stopped_sessions_stray_open_chunk_is_finished_not_dropped(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, n_mic=1, n_call=1, stop=False)
    c = TrackChunker(tmp_path / "scratch", chunk_seconds=60)
    c.count = 1
    c.write(np.full(80, 5, np.int16), t=1.0, rate=8000)
    for part in (tmp_path / "scratch").iterdir():   # left behind by a close that raised
        shutil.copy(part, s.dir / "call")
    c.close()
    s.stop("user", T)
    up.step()
    assert srv.finished[s.id] == {"mic": 1, "call": 2}
    assert not list(s.dir.rglob("*.part"))


def test_sessions_lists_every_call_oldest_first_for_the_tray(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    a, b = make_session(tmp_path), make_session(tmp_path)
    a.local.update(status="review_open", title="Weekly sync", review_url="http://r/a")
    b.local.update(status="failed", error="no audio")
    got = up.sessions()
    assert [(c["id"], c["status"], c["title"], c["review_url"]) for c in got] == [
        (a.id, "review_open", "Weekly sync", "http://r/a"), (b.id, "failed", None, None)]
    assert up.last_session() == got[-1]


def test_failure_line_shows_with_a_dry_run_recorded_after_the_failed_call(tmp_path):
    # the Windows laptop T4: U1 ready to review, U3 failed, then dry-run recordings (U4, W4) were the newest folders
    srv, up, now, ev, _ = setup(tmp_path)
    a, b = (make_session(tmp_path, sid=new_ulid(now_ms=ms)) for ms in (1000, 2000))
    srv.status[a.id] = {"status": "review_open", "review_url": "http://r/a", "title": "Weekly sync",
                        "duration_s": 60, "error": None, "auto_file_at": None}
    srv.status[b.id] = {"status": "failed", "review_url": None, "title": None, "duration_s": None,
                        "error": "no audio was uploaded", "auto_file_at": None}
    up.step()
    now[0] += 100
    up.step()
    dry = make_session(tmp_path, sid=new_ulid(now_ms=3000))
    dry.local.update(dry_run=True)
    c = menu_calls(up.sessions())
    assert c["review"]["id"] == a.id and c["failed"] is True


def discard(s):
    s.local.update(discarded=True)
    for track in ("mic", "call"):
        shutil.rmtree(s.dir / track, ignore_errors=True)


def test_discarded_session_is_deleted_on_the_server_then_locally(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    up.step()
    assert s.id in srv.chunks
    discard(s)
    up.step()
    assert srv.deleted == [s.id] and s.id not in srv.chunks and s.id not in srv.finished
    assert not s.dir.exists()


def test_discarded_session_waits_for_the_server_and_is_never_listed(tmp_path):
    srv, up, now, ev, _ = setup(tmp_path)
    s = make_session(tmp_path, stop=False)
    discard(s)
    srv.down = True
    up.step()
    assert s.dir.exists() and up.sessions() == [] and up.pending_seconds() == 0.0
    srv.down = False
    now[0] += 100
    up.step()
    assert not s.dir.exists() and srv.deleted == [s.id] and srv.manifest_puts == 0
