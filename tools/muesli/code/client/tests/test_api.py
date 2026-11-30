import hashlib
import json

import httpx

from muesli_win.api import Api, device_info


def test_paths_headers_and_hash():
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path.endswith("/healthz"):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(201, json={"sha256": req.headers.get("X-Content-SHA256")})

    api = Api("https://h.example/muesli", "muesli-win/0.1.0 the Windows laptop", transport=httpx.MockTransport(handler))
    assert api.healthz()
    assert api.put_chunk("S" * 26, "mic", "0003.flac", b"abc") == 201
    r = seen[1]
    assert r.method == "PUT" and r.url.path == "/muesli/api/sessions/" + "S" * 26 + "/chunks/mic/0003.flac"
    assert r.headers["X-Content-SHA256"] == hashlib.sha256(b"abc").hexdigest()
    assert r.headers["X-Device-Info"] == "muesli-win/0.1.0 the Windows laptop"
    assert seen[0].url.path == "/muesli/api/healthz"


def test_healthz_false_on_network_error():
    def handler(req):
        raise httpx.ConnectError("down", request=req)
    assert Api("https://h.example/muesli", "x", transport=httpx.MockTransport(handler)).healthz() is False


def test_finish_returns_status_and_body():
    def handler(req):
        assert json.loads(req.content) == {"chunks": {"mic": 2, "call": 1}}
        return httpx.Response(409, json={"missing": ["mic/0001.flac"]})
    code, body = Api("https://h.example/muesli", "x", transport=httpx.MockTransport(handler)).finish("A" * 26, {"mic": 2, "call": 1})
    assert code == 409 and body == {"missing": ["mic/0001.flac"]}


def test_device_info_shape():
    assert device_info("0.1.0").startswith("muesli-win/0.1.0 ")
