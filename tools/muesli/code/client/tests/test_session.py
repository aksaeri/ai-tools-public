import json
import shutil
from datetime import datetime, timedelta, timezone

import numpy as np
import soundfile as sf

from muesli_win.chunker import TrackChunker
from muesli_win.session import LocalState, Session, recover_crashed

TZ = timezone(timedelta(hours=11))
T = datetime(2026, 10, 14, 8, 0, 53, tzinfo=TZ)


def start(root):
    return Session.start(root, mic_device="OBSBOT", call_device="Speakers [Loopback]",
                         t0=100.0, started_at=T, client_version="0.1.0")


def test_start_writes_contract_manifest(tmp_path):
    s = start(tmp_path)
    m = json.loads((tmp_path / s.id / "session.json").read_text())
    assert m == {"id": s.id, "client_version": "0.1.0", "started_at": "2026-10-14T08:00:53+11:00",
                 "t0": 100.0, "mic_device": "OBSBOT", "call_device": "Speakers [Loopback]",
                 "device_changes": [], "pauses": [], "people": [], "stopped_at": None, "stop_reason": None}
    assert (tmp_path / s.id / "mic").is_dir() and (tmp_path / s.id / "call").is_dir()
    assert s.local.get("stopped") is False and s.local.get("manifest_version") == 1


def test_changes_bump_manifest_version(tmp_path):
    s = start(tmp_path)
    s.pause(110.0)
    assert s.paused
    s.resume(130.0)
    s.add_person("hugo-lindqvist", "Hugo Lindqvist", 140.0)
    s.add_person(None, "Rob from Acme", 141.0)
    s.device_change("call", 150.0, "Headphones [Loopback]")
    s.stop("user", T + timedelta(minutes=25))
    m = json.loads((tmp_path / s.id / "session.json").read_text())
    assert m["pauses"] == [{"start_t": 110.0, "end_t": 130.0}]
    assert m["people"][1] == {"id": None, "name": "Rob from Acme", "added_t": 141.0}
    assert m["device_changes"] == [{"track": "call", "t": 150.0, "device": "Headphones [Loopback]"}]
    assert m["stopped_at"] == "2026-10-14T08:25:53+11:00" and m["stop_reason"] == "user"
    assert s.local.get("stopped") is True
    assert s.local.get("manifest_version") == 7


def test_stop_while_paused_closes_pause(tmp_path):
    s = start(tmp_path)
    s.pause(110.0)
    s.stop("user", T, last_t=115.0)
    assert s.manifest["pauses"] == [{"start_t": 110.0, "end_t": 115.0}]


def test_pause_twice_is_one_pause(tmp_path):
    s = start(tmp_path)
    s.pause(110.0)
    s.pause(111.0)
    assert len(s.manifest["pauses"]) == 1


def test_load_round_trips(tmp_path):
    s = start(tmp_path)
    s.add_person("x", "X", 1.0)
    s2 = Session.load(tmp_path / s.id)
    assert s2.manifest == s.manifest and s2.id == s.id


def test_recover_crashed_session(tmp_path):
    s = start(tmp_path)
    (s.dir / "mic" / "0000.flac").write_bytes(b"x")
    (s.dir / "mic" / "0000.jsonl").write_text("{}")
    (s.dir / "mic" / "0001.flac.part").write_bytes(b"half")
    (s.dir / "call" / "0000.jsonl.part").write_text("half")
    done = start(tmp_path)
    done.stop("user", T)
    later = T + timedelta(hours=1)
    assert recover_crashed(tmp_path, later) == [s.id]
    r = Session.load(s.dir)
    assert r.manifest["stop_reason"] == "crash"
    assert r.manifest["stopped_at"] == "2026-10-14T09:00:53+11:00"
    assert r.local.get("stopped") is True
    assert not list(s.dir.rglob("*.part"))
    assert (s.dir / "mic" / "0000.flac").exists()
    assert Session.load(done.dir).manifest["stop_reason"] == "user"


def test_two_local_states_never_drop_each_others_keys(tmp_path):
    p = tmp_path / "local.json"
    a, b = LocalState(p), LocalState(p)
    a.update(sent=["mic/0000.flac"])
    b.update(stopped=True)
    a.incr("manifest_version")
    c = LocalState(p)
    assert c.get("sent") == ["mic/0000.flac"] and c.get("stopped") is True and c.get("manifest_version") == 1


def test_local_state_survives_garbage(tmp_path):
    p = tmp_path / "local.json"
    p.write_text("{bad")
    ls = LocalState(p)
    assert ls.get("sent", []) == []
    ls.update(sent=["mic/0000.flac"])
    assert LocalState(p).get("sent") == ["mic/0000.flac"]


def test_dry_run_session_is_marked_and_recovery_keeps_the_mark(tmp_path):
    s = Session.start(tmp_path, mic_device="m", call_device="c", t0=0.0, started_at=T,
                      client_version="0.1.0", dry_run=True)
    assert json.loads((s.dir / "local.json").read_text())["dry_run"] is True
    assert start(tmp_path).local.get("dry_run") is False
    recover_crashed(tmp_path, T)
    assert Session.load(s.dir).local.get("dry_run") is True


def test_recover_crashed_keeps_the_open_chunks_audio(tmp_path):
    s = start(tmp_path)
    live = {t: TrackChunker(s.dir / t, chunk_seconds=60) for t in ("mic", "call")}
    for i in range(5):
        for c in live.values():
            c.write(np.full(480, 7, np.int16), t=1.0 + i * 0.01, rate=48000)
    root = tmp_path / "after-kill"
    shutil.copytree(s.dir, root / s.id)        # only what was flushed when the process died
    assert recover_crashed(root, T) == [s.id]
    for t in ("mic", "call"):
        d = root / s.id / t
        assert sorted(p.name for p in d.iterdir()) == ["0000.flac", "0000.jsonl"]
        assert sf.info(d / "0000.flac").frames == 2400
    for c in live.values():
        c.close()


def test_recover_crashed_leaves_a_discarded_session_alone(tmp_path):
    s = Session.start(tmp_path, mic_device="m", call_device="c", t0=0.0, started_at=T, client_version="0.1.0")
    s.local.update(discarded=True)
    assert recover_crashed(tmp_path, T) == []
    assert Session.load(s.dir).manifest["stop_reason"] is None
