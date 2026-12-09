"""Confidential recordings kept on the Mac (docs/superpowers/specs/2026-12-03-muesli-local-mode-design.md)."""
import logging
import sys
from pathlib import Path

from muesli_win.mac.tray import menu_items
from muesli_win.session import Session
from muesli_win.uploader import Uploader

from test_app import advance, env  # noqa: F401  (fixture)

SID = "01M82TRXNRGB2FXEWRZZBA8WMJ"
LOCAL_ITEM = "Private next recording (on this Mac)"
log = logging.getLogger("t")


def _manifest(e):
    return e["app"].session.manifest


def test_local_next_marks_only_the_next_recording(env):
    app = env["app"]
    app.local_available = True
    app.toggle_local_next()
    assert app.local_next
    app.start()
    assert _manifest(env)["local"] is True and app.model()["private"] is True
    assert not app.local_next                      # one recording, then it switches back
    app.stop("user")
    app.start()
    assert "local" not in _manifest(env) and app.model()["private"] is False


def test_local_menu_item_only_when_available_and_idle(env):
    app = env["app"]
    calls = {"review": None, "failed": False}
    assert LOCAL_ITEM not in [i.get("label") for i in menu_items(app, calls)]
    app.local_available = True
    item = next(i for i in menu_items(app, calls) if i.get("id") == "local_next")
    assert item == {"id": "local_next", "label": LOCAL_ITEM, "enabled": True, "checked": False}
    app.toggle_local_next()
    assert next(i for i in menu_items(app, calls) if i.get("id") == "local_next")["checked"] is True
    app.start()
    assert "local_next" not in [i.get("id") for i in menu_items(app, calls)]


def test_toggle_does_nothing_when_local_mode_is_unavailable(env):
    app = env["app"]
    app.toggle_local_next()
    assert not app.local_next


def test_review_opens_the_local_server_link(env):
    app = env["app"]
    app.review(f"http://127.0.0.1:8108/review/{SID}")
    assert env["opened"] == [f"http://127.0.0.1:8108/review/{SID}"]
    app.review(f"http://127.0.0.1:9999/review/{SID}")          # never another local port as is,
    assert env["opened"][-1] == f"http://127.0.0.1:8108/review/{SID}"   # and never the remote server


# -- uploads go to the local server only ------------------------------------------------

class Api:
    def __init__(self, name, calls):
        self.name, self.calls = name, calls

    def healthz(self):
        return True

    def put_manifest(self, sid, m):
        self.calls.append((self.name, "manifest")); return 200

    def put_chunk(self, sid, track, name, data):
        self.calls.append((self.name, "chunk")); return 201

    def finish(self, sid, counts):
        self.calls.append((self.name, "finish")); return 202, {"status": "queued"}

    def status(self, sid):
        self.calls.append((self.name, "status")); return {"status": "processing"}

    def discard(self, sid):
        self.calls.append((self.name, "discard")); return 200


def _stopped_local_session(root: Path) -> Session:
    import numpy as np
    from datetime import datetime, timezone

    from muesli_win.chunker import TrackChunker
    s = Session.start(root, mic_device="m", call_device="c", t0=0.0, started_at=datetime.now(timezone.utc),
                      client_version="t", session_id=SID, local=True)
    for tr in ("mic", "call"):
        c = TrackChunker(s.dir / tr, 60)
        c.write(np.zeros(1600, dtype="<i2"), 0.1, 16000)
        c.close()
    s.stop("user", datetime.now(timezone.utc), 0.2)
    return s


def test_local_session_goes_to_the_local_api_only(tmp_path):
    calls = []
    _stopped_local_session(tmp_path)
    up = Uploader(tmp_path, Api("the server", calls), log, local_api=Api("local", calls))
    up.step()
    assert calls and all(name == "local" for name, _ in calls)
    assert ("local", "finish") in calls


def test_local_session_waits_when_there_is_no_local_server(tmp_path):
    calls = []
    s = _stopped_local_session(tmp_path)
    up = Uploader(tmp_path, Api("the server", calls), log)
    up.step()
    assert calls == []
    assert list((s.dir / "mic").glob("*.flac"))     # still on disk, waiting


def test_local_server_env(tmp_path):
    from muesli_win.mac import localserver
    env = localserver.env(home=tmp_path, vault_dir=Path("/v"), exe="/app/muesli", port=8108)
    assert env["MUESLI_DATA_DIR"] == str(tmp_path / "local")
    assert env["MUESLI_VAULT_DIR"] == "/v"
    assert env["MUESLI_PORT"] == "8108"
    assert env["MUESLI_PUBLIC_BASE"] == "http://127.0.0.1:8108"
    assert env["MUESLI_ALLOWED_HOSTS"] == "127.0.0.1,localhost"
    assert env["MUESLI_TRANSCRIBER"] == "local"
    assert env["MUESLI_LOCAL_ENGINE"] == "/app/muesli"
    assert "SONIOX_API_KEY" not in env and "OPENROUTER_API_KEY" not in env


def test_local_server_start_command(tmp_path):
    from muesli_win.mac import localserver
    seen = {}

    def popen(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return object()
    localserver.start(home=tmp_path, vault_dir=Path("/v"), exe="/app/muesli", popen=popen)
    assert seen["cmd"] == [sys.executable, "-m", "muesli_server.cli", "serve"]
    assert seen["env"]["MUESLI_TRANSCRIBER"] == "local"


# -- from the review of the first build ------------------------------------------------

def test_file_as_is_for_a_confidential_call_goes_to_the_local_server(env):
    app = env["app"]
    app.local_available = True
    filed = []

    class LocalApi:
        def file_as_is(self, sid):
            filed.append(sid); return 202
    app.local_api = LocalApi()
    app.toggle_local_next()
    app.start()
    sid = app.session.id
    app.stop("user")
    app.file_as_is(sid)
    assert filed == [sid] and env["api"].filed == []


def test_file_as_is_for_a_confidential_call_with_no_local_server_sends_nothing(env):
    app = env["app"]
    app.local_available = True
    app.toggle_local_next()
    app.start()
    sid = app.session.id
    app.stop("user")
    app.file_as_is(sid)
    assert env["api"].filed == []


def test_a_confidential_start_does_not_ask_the_server_for_people(env):
    app = env["app"]
    app.local_available = True
    calls = []
    env["api"].people = lambda: calls.append(1) or {"people": []}
    app.toggle_local_next()
    app.start()
    assert calls == []


def test_discarded_local_session_with_the_local_server_down_does_not_stall_others(tmp_path):
    import httpx
    calls = []

    class Down(Api):
        def discard(self, sid):
            raise httpx.ConnectError("refused")
    s = _stopped_local_session(tmp_path)
    s.local.update(discarded=True)
    up = Uploader(tmp_path, Api("the server", calls), log, local_api=Down("local", calls))
    up.step()
    assert up.healthy


def test_local_server_port_comes_from_the_endpoint(tmp_path):
    from muesli_win.mac import localserver
    assert localserver.port_of("http://127.0.0.1:8200") == 8200
    assert localserver.port_of("http://127.0.0.1") == localserver.PORT


class Proc:
    def __init__(self, exits_after=None):
        self.n, self.exits_after = 0, exits_after

    def poll(self):
        self.n += 1
        return 1 if self.exits_after is not None and self.n > self.exits_after else None


class Health:
    def __init__(self, ok_after):
        self.n, self.ok_after = 0, ok_after

    def healthz(self):
        self.n += 1
        return self.n > self.ok_after


def test_wait_healthy():
    from muesli_win.mac.localserver import wait_healthy
    nap = lambda s: None
    assert wait_healthy(Health(2), Proc(), sleep=nap) is True
    assert wait_healthy(Health(0), Proc(exits_after=0), sleep=nap) is False          # exited at once
    # an old server on the port answers, but ours has died (couldn't bind): not ours, so off
    assert wait_healthy(Health(0), Proc(exits_after=1), sleep=nap) is False
    assert wait_healthy(Health(10**9), Proc(), seconds=0.05, sleep=nap) is False


def test_local_server_env_names_its_parent(tmp_path):
    import os
    from muesli_win.mac import localserver
    assert localserver.env(home=tmp_path, vault_dir=tmp_path, exe="x")["MUESLI_PARENT_PID"] == str(os.getpid())


# -- from the 4 Dec security review ----------------------------------------------------

def test_local_server_env_has_no_path_prefix_and_carries_the_token(tmp_path):
    from muesli_win.mac import localserver
    e = localserver.env(home=tmp_path, vault_dir=tmp_path, exe="x", token="t0k")
    assert e["MUESLI_PUBLIC_PATH"] == "" and e["MUESLI_LOCAL_TOKEN"] == "t0k"


def test_wait_healthy_checks_the_proof():
    import hashlib, hmac
    from muesli_win.mac.localserver import wait_healthy

    class Api:
        def __init__(self, key):
            self.key = key

        def health_proof(self, nonce):
            return hmac.new(self.key, nonce.encode(), hashlib.sha256).hexdigest()
    nap = lambda s: None
    assert wait_healthy(Api(b"t0k"), Proc(), token="t0k", sleep=nap) is True
    assert wait_healthy(Api(b"someone-else"), Proc(), token="t0k", seconds=0.05, sleep=nap) is False


def test_local_api_stops_when_its_server_has_died():
    import httpx
    import pytest
    from muesli_win.mac.localserver import GuardedApi
    proc = Proc()

    class Inner:
        def put_manifest(self, sid, m):
            return 200
    g = GuardedApi(Inner(), proc)
    g.mark_verified()
    assert g.put_manifest("s", {}) == 200
    proc.exits_after = 0
    with pytest.raises(httpx.ConnectError):
        g.put_manifest("s", {})


def test_a_loopback_review_link_is_never_rebuilt_on_the_remote_server(env):
    app = env["app"]
    app.cfg["local_endpoint"] = "http://127.0.0.1:8108"
    app.review(f"http://localhost:8108/review/{SID}")
    assert env["opened"] == [f"http://127.0.0.1:8108/review/{SID}"]


def test_api_sends_the_token():
    import httpx
    from muesli_win.api import Api
    seen = {}

    def handler(request):
        seen["token"] = request.headers.get("x-muesli-token")
        return httpx.Response(200, json={"people": []})
    Api("http://127.0.0.1:8108", "t", transport=httpx.MockTransport(handler), token="t0k").people()
    assert seen["token"] == "t0k"


def test_a_session_discarded_mid_upload_is_skipped_quietly(tmp_path, caplog):
    import shutil
    calls = []
    s = _stopped_local_session(tmp_path)
    s.manifest.pop("local")
    s.save()

    class Racing(Api):
        def put_chunk(self, sid, track, name, data):
            if track == "mic":                      # the app's discard lands after the chunks were listed
                s.local.update(discarded=True)
                shutil.rmtree(s.dir / "call", ignore_errors=True)
            return 201
    up = Uploader(tmp_path, Racing("the server", calls), log)
    with caplog.at_level("INFO"):
        up.step()
    assert "discarded during upload" in caplog.text and "Traceback" not in caplog.text


def test_a_call_discarded_on_the_review_page_is_tidied_away(tmp_path):
    from muesli_win.uploader import Uploader
    s = _stopped_local_session(tmp_path)
    s.manifest.pop("local"); s.save()
    s.local.update(finished=True, status="review_open")

    class A(Api):
        def status(self, sid):
            return {"status": "discarded"}
    Uploader(tmp_path, A("the server", []), log).step()
    assert not s.dir.exists()
