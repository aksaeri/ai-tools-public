import json, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
from voice_key_win.client import TranscribeError, healthz, transcribe

class Stub(BaseHTTPRequestHandler):
    responses = {}          # path -> (status, body_dict)
    seen = []               # (path, headers, body_len)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        Stub.seen.append((self.path, dict(self.headers), len(body)))
        status, payload = Stub.responses.get(self.path.split("?")[0], (500, {"error": "unset"}))
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        self.do_POST()
    def log_message(self, *a):
        pass

@pytest.fixture()
def server():
    srv = HTTPServer(("127.0.0.1", 0), Stub)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    Stub.responses, Stub.seen = {}, []
    yield f"http://127.0.0.1:{srv.server_port}/voice"
    srv.shutdown()

OK = {"id": "x1", "raw": "hello there", "cleaned": "Hello there.",
      "fmt": False, "bytes": 3, "stt_s": 0.2, "cleanup_s": 0.3, "cleanup_warning": None}

def test_transcribe_success(server):
    Stub.responses["/voice/transcribe"] = (200, OK)
    r = transcribe(server, b"abc", "voice-key-win: default", timeout=5)
    assert (r.raw, r.cleaned, r.id) == ("hello there", "Hello there.", "x1")
    path, headers, blen = Stub.seen[0]
    assert headers["Content-Type"] == "audio/flac" and blen == 3
    info = json.loads(urllib.parse.unquote(headers["X-Device-Info"]))
    assert info["label"] == "voice-key-win: default"

def test_500_is_retryable(server):
    Stub.responses["/voice/transcribe"] = (500, {"error": "boom"})
    with pytest.raises(TranscribeError) as e:
        transcribe(server, b"abc", "l", timeout=5)
    assert e.value.status == 500 and e.value.retryable

def test_400_not_retryable(server):
    Stub.responses["/voice/transcribe"] = (400, {"error": "empty body"})
    with pytest.raises(TranscribeError) as e:
        transcribe(server, b"abc", "l", timeout=5)
    assert e.value.status == 400 and not e.value.retryable
    assert "empty body" in e.value.message

def test_connection_refused_retryable():
    with pytest.raises(TranscribeError) as e:
        transcribe("http://127.0.0.1:1/voice", b"abc", "l", timeout=2)
    assert e.value.status is None and e.value.retryable

def test_healthz(server):
    Stub.responses["/voice/healthz"] = (200, {"ok": True})
    assert healthz(server)
    Stub.responses["/voice/healthz"] = (500, {"ok": False})
    assert not healthz(server)
    assert not healthz("http://127.0.0.1:1/voice", timeout=1)
