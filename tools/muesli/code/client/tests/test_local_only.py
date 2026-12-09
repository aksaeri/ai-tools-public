"""Local-only mode: a Mac with no home server. Every recording is kept on the Mac, and
nothing ever contacts the configured endpoint."""
import logging
from datetime import timedelta

import pytest

from muesli_win import config
from muesli_win.app import MuesliApp
from muesli_win.config import DEFAULTS
from muesli_win.mac.tray import menu_items
from muesli_win.people import People
from muesli_win.uploader import Uploader

from test_app import T, FakeRecorder, FakeUi, FakeUploader, Notes
from test_local_mode import SID, Api, _stopped_local_session

log = logging.getLogger("t")
CALLS = {"review": None, "failed": False}


class Remote:
    """The home server: any use at all fails the test."""
    def __getattr__(self, name):
        raise AssertionError(f"local only, but the endpoint was asked for {name}")


class LocalApi:
    def __init__(self):
        self.asked = 0

    def people(self):
        self.asked += 1
        return {"people": [], "recent": [{"id": None, "name": "Kim Park", "last_used": "2026-12-01T10:00:00+11:00"}]}

    def file_as_is(self, sid):
        return 202


@pytest.fixture
def lo(tmp_path):
    now = [0.0]
    app = MuesliApp(dict(DEFAULTS, local_only=True), log, sessions_root=tmp_path / "sessions",
                    recorder_factory=lambda d, **kw: FakeRecorder(d, **kw), uploader=FakeUploader(),
                    people=People(tmp_path / "cache.json", tmp_path / "recents.json"), api=Remote(),
                    notifier=Notes(), ui=FakeUi(), clock=lambda: now[0], wall=lambda: T + timedelta(seconds=now[0]),
                    spawn=lambda fn, *a: fn(*a))
    app.local_api = LocalApi()
    return app


def test_defaults_are_off_and_unnamed(tmp_path):
    cfg = config.load(tmp_path / "config.json", log)
    assert cfg["local_only"] is False and cfg["my_name"] is None


def test_my_name_must_be_text(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"my_name": 7, "local_only": "yes"}')
    cfg = config.load(p, log)
    assert cfg["my_name"] is None and cfg["local_only"] is False
    p.write_text('{"my_name": "Sam Lee", "local_only": true}')
    cfg = config.load(p, log)
    assert cfg["my_name"] == "Sam Lee" and cfg["local_only"] is True


def test_every_recording_is_kept_on_the_mac(lo):
    lo.start()
    assert lo.session.manifest["local"] is True and lo.model()["private"] is True
    lo.stop("user")
    lo.start()                                       # not just the next one
    assert lo.session.manifest["local"] is True


def test_the_private_item_is_not_offered(lo):
    lo.local_ready()
    assert "local_next" not in [i.get("id") for i in menu_items(lo, CALLS)]
    lo.toggle_local_next()
    assert lo.local_next is False


def test_startup_and_recording_never_touch_the_endpoint(lo):
    lo.startup()                     # people refresh and an upload pass: Remote would raise
    lo.start()
    lo.stop("user")


def test_people_come_from_the_local_server_once_it_answers(lo):
    lo.startup()
    assert lo.local_api.asked == 1   # at startup the local server may not answer yet: it's tried, quietly
    lo.local_ready()
    assert lo.local_api.asked == 2
    assert [r["name"] for r in lo.people.recents()] == ["Kim Park"]


def test_file_as_is_for_a_home_server_session_sends_nothing(lo, tmp_path):
    lo.api = None
    lo.file_as_is(SID)               # no session folder, so not local: and there's no home server


def test_uploader_without_a_home_server(tmp_path):
    calls = []
    _stopped_local_session(tmp_path)
    up = Uploader(tmp_path, None, log, local_api=Api("local", calls))
    up.step()
    assert calls and all(name == "local" for name, _ in calls) and up.healthy


def test_a_home_server_session_waits_when_there_is_none(tmp_path):
    from test_local_mode import Session
    import numpy as np
    from datetime import datetime, timezone
    from muesli_win.chunker import TrackChunker
    s = Session.start(tmp_path, mic_device="m", call_device="c", t0=0.0, started_at=datetime.now(timezone.utc),
                      client_version="t", session_id=SID)
    for tr in ("mic", "call"):
        c = TrackChunker(s.dir / tr, 60)
        c.write(np.zeros(1600, dtype="<i2"), 0.1, 16000)
        c.close()
    s.stop("user", datetime.now(timezone.utc), 0.2)
    up = Uploader(tmp_path, None, log, local_api=Api("local", []))
    up.step()
    assert up.healthy and list((s.dir / "mic").glob("*.flac"))


@pytest.mark.parametrize("platform,refused", [("win32", True), ("linux", True), ("darwin", False)])
def test_local_only_is_refused_off_the_mac(platform, refused):
    assert bool(config.local_only_refusal({"local_only": True}, platform)) is refused
    assert config.local_only_refusal({"local_only": False}, platform) is None


def test_my_name_reaches_the_local_server(tmp_path):
    from pathlib import Path
    from muesli_win.mac import localserver
    e = localserver.env(home=tmp_path, vault_dir=Path("/v"), exe="/x", me_name="  Sam Lee ")
    assert e["MUESLI_ME_NAME"] == "Sam Lee"
    for blank in (None, "", "  "):
        assert "MUESLI_ME_NAME" not in localserver.env(home=tmp_path, vault_dir=Path("/v"), exe="/x", me_name=blank)


# -- from the 9 Dec audit of the published code ------------------------------------------

def test_local_only_never_opens_a_review_link_off_the_mac(lo):
    opened = []
    lo.open_url = opened.append
    lo.review(f"https://your-server.example/muesli/review/{SID}")
    lo.review(f"https://elsewhere.example/review/{SID}")
    assert opened == []
    lo.review(f"http://127.0.0.1:8108/review/{SID}")
    assert opened == [f"http://127.0.0.1:8108/review/{SID}"]


def test_a_loopback_api_ignores_the_system_proxy(monkeypatch):
    from muesli_win.api import Api
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    for url in ("http://127.0.0.1:8108", "http://localhost:8108", "http://[::1]:8108"):
        assert not Api(url, "t").http._mounts, url          # no proxy transport mounted
    assert Api("https://your-server.example/muesli", "t").http._mounts   # a remote server keeps the user's proxy


def test_the_health_check_carries_no_token():
    import httpx
    from muesli_win.api import Api
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("x-muesli-token")))
        return httpx.Response(200, json={"ok": True, "proof": "x", "people": []})
    api = Api("http://127.0.0.1:8108", "t", transport=httpx.MockTransport(handler), token="t0k")
    api.healthz()
    api.health_proof("n")
    api.people()
    assert seen == [("/api/healthz", None), ("/api/healthz", None), ("/api/people", "t0k")]


class Recording:
    """An Api that records every call that reaches it."""
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*a, **k):
            self.calls.append(name)
            return {"status": {"status": "queued"}, "finish": (202, {"status": "queued"}), "people": {"people": []},
                    "put_manifest": 200}.get(name, 201)
        return call


class Alive:
    def poll(self):
        return None


def test_nothing_reaches_the_local_port_before_the_proof(tmp_path):
    import httpx
    from muesli_win.mac.localserver import GuardedApi
    inner = Recording()
    g = GuardedApi(inner, Alive())
    s = _stopped_local_session(tmp_path)
    up = Uploader(tmp_path, None, log, local_api=g)
    up.step()                                         # the first pass, at startup
    for call in (lambda: g.people(), lambda: g.put_manifest(SID, {}), lambda: g.file_as_is(SID)):
        with pytest.raises(httpx.ConnectError):
            call()
    assert inner.calls == []
    assert list((s.dir / "mic").glob("*.flac"))        # still here: nothing was "accepted" by an impostor
    g.health_proof("n")                               # the health check may go before (it carries no token)
    assert inner.calls == ["health_proof"]
    g.mark_verified()
    up._next_try = 0.0
    up.step()
    assert "put_manifest" in inner.calls and "finish" in inner.calls


def test_wait_healthy_verifies_only_on_a_good_proof():
    import hashlib
    import hmac
    from muesli_win.mac.localserver import GuardedApi, wait_healthy

    class Server:
        def __init__(self, key):
            self.key = key

        def health_proof(self, nonce):
            return hmac.new(self.key, nonce.encode(), hashlib.sha256).hexdigest()
    impostor = GuardedApi(Server(b"someone-else"), Alive())
    assert wait_healthy(impostor, Alive(), token="t0k", seconds=0.05, sleep=lambda s: None) is False
    assert not impostor.verified
    ours = GuardedApi(Server(b"t0k"), Alive())
    assert wait_healthy(ours, Alive(), token="t0k", sleep=lambda s: None) is True
    assert ours.verified


def test_local_only_makes_a_private_notes_folder(tmp_path):
    import stat
    from muesli_win.mac.localserver import make_notes_folder
    d = make_notes_folder(tmp_path / "Notes")
    assert stat.S_IMODE(d.stat().st_mode) == 0o700
    other = tmp_path / "Shared"
    (other / "Meetings").mkdir(parents=True)
    (other / "Meetings").chmod(0o755)
    make_notes_folder(other)
    assert stat.S_IMODE((other / "Meetings").stat().st_mode) == 0o755
