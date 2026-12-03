"""HTTP client for the muesli-server contract (docs/design/2026-10-14-client-server-contract.md)."""
import hashlib
import socket
import sys

import httpx


def device_info(version: str) -> str:
    app = "muesli-mac" if sys.platform == "darwin" else "muesli-win"
    return f"{app}/{version} {socket.gethostname()}"


class Api:
    def __init__(self, base_url: str, device_info: str, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None, token: str | None = None):
        headers = {"X-Device-Info": device_info}
        if token:
            headers["X-Muesli-Token"] = token      # the Mac's own server takes only the client that started it
        self.http = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                 headers=headers)

    def healthz(self) -> bool:
        try:
            r = self.http.get("/api/healthz")
            return r.status_code == 200 and bool(r.json().get("ok"))
        except (httpx.HTTPError, ValueError):
            return False

    def health_proof(self, nonce: str) -> str | None:
        """The Mac's own server answers a nonce with an HMAC of its launch token."""
        try:
            r = self.http.get("/api/healthz", params={"nonce": nonce})
            return r.json().get("proof") if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None

    def people(self) -> dict:
        r = self.http.get("/api/people")
        r.raise_for_status()
        return r.json()

    def put_manifest(self, sid: str, manifest: dict) -> int:
        return self.http.put(f"/api/sessions/{sid}/manifest", json=manifest).status_code

    def put_chunk(self, sid: str, track: str, name: str, data: bytes) -> int:
        ctype = "audio/flac" if name.endswith(".flac") else "application/x-ndjson"
        r = self.http.put(f"/api/sessions/{sid}/chunks/{track}/{name}", content=data,
                          headers={"X-Content-SHA256": hashlib.sha256(data).hexdigest(), "Content-Type": ctype})
        return r.status_code

    def finish(self, sid: str, counts: dict[str, int]) -> tuple[int, dict]:
        r = self.http.post(f"/api/sessions/{sid}/finish", json={"chunks": counts})
        try:
            body = r.json()
        except ValueError:
            body = {}
        return r.status_code, body if isinstance(body, dict) else {}

    def status(self, sid: str) -> dict:
        r = self.http.get(f"/api/sessions/{sid}")
        r.raise_for_status()
        return r.json()

    def discard(self, sid: str) -> int:
        return self.http.delete(f"/api/sessions/{sid}").status_code

    def file_as_is(self, sid: str) -> int:
        return self.http.post(f"/api/sessions/{sid}/file").status_code
