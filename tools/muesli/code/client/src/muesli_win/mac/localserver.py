"""The Mac's own muesli server, for recordings kept on the Mac (local mode).

The same muesli-server as the server's, bound to 127.0.0.1, with on-device
transcription (`muesli transcribe`, in muesli.app) instead of Soniox, no title
model, and notes filed into the Mac's copy of the vault as `source: muesli_local`.
It gets no API keys: nothing it does needs one."""
import os
import subprocess
import sys
from pathlib import Path

PORT = 8108


def port_of(endpoint: str) -> int:
    """The port in the client's local_endpoint setting, so the two can't disagree."""
    from urllib.parse import urlsplit
    return urlsplit(endpoint).port or PORT
def make_notes_folder(vault_dir: Path) -> Path:
    """<vault>/Meetings for local-only mode, readable by this user only when muesli makes it.
    An existing folder is left as it is."""
    d = Path(vault_dir) / "Meetings"
    if not d.exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        d.mkdir(mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    return d


PASS_THROUGH = ("HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE")


def env(*, home: Path, vault_dir: Path, exe: str, port: int = PORT, token: str | None = None,
        me_name: str | None = None) -> dict:
    e = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
    e.update(MUESLI_DATA_DIR=str(Path(home) / "local"), MUESLI_VAULT_DIR=str(vault_dir), MUESLI_PORT=str(port),
             MUESLI_PUBLIC_BASE=f"http://127.0.0.1:{port}", MUESLI_ALLOWED_HOSTS="127.0.0.1,localhost",
             MUESLI_TRANSCRIBER="local", MUESLI_LOCAL_ENGINE=exe, PYTHONUNBUFFERED="1",
             MUESLI_PARENT_PID=str(os.getpid()),   # it exits when this process does
             MUESLI_PUBLIC_PATH="")                 # no proxy strips a prefix on 127.0.0.1
    if token:
        e["MUESLI_LOCAL_TOKEN"] = token             # its API answers only this client
    if me_name and me_name.strip():
        e["MUESLI_ME_NAME"] = me_name.strip()       # the user's own lines in the transcript
    return e


def start(*, home: Path, vault_dir: Path, exe: str, port: int = PORT, popen=subprocess.Popen, log=None,
          token: str | None = None, me_name: str | None = None):
    """Start it; its output goes to local-server.log in muesli's folder."""
    out = log if log is not None else open(Path(home) / "local-server.log", "ab")
    return popen([sys.executable, "-m", "muesli_server.cli", "serve"],
                 env=env(home=home, vault_dir=vault_dir, exe=exe, port=port, token=token, me_name=me_name),
                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)


def wait_healthy(api, proc, seconds: float = 20.0, sleep=None, token: str | None = None) -> bool:
    """True once our own server answers. With a token, it must prove it holds it (an HMAC of a fresh
    nonce): another program that got the port first can't, so nothing private is ever sent to it.
    Without one, a health answer while our process still runs (older check). False if it exited or
    never answered: local mode then stays off."""
    import hashlib
    import hmac
    import secrets
    import time
    sleep = sleep or time.sleep
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False
        if token:
            nonce = secrets.token_hex(16)
            want = hmac.new(token.encode(), nonce.encode(), hashlib.sha256).hexdigest()
            got = api.health_proof(nonce)
            if got is not None and hmac.compare_digest(got, want):
                if proc.poll() is not None:
                    return False
                verified = getattr(api, "mark_verified", None)
                if verified is not None:
                    verified()                  # only now may the client send it anything
                return True
        elif api.healthz():
            sleep(1.0)
            return proc.poll() is None
        sleep(0.25)
    return False


class GuardedApi:
    """The local server's Api. It sends nothing until wait_healthy has checked the server's proof
    that it holds this launch's token, and nothing once that server has exited: a program that got
    the port first, or takes the freed port, gets nothing (the uploader treats it as unreachable).
    Only the health check, which carries no token, goes out before the proof."""

    UNGUARDED = ("healthz", "health_proof")

    def __init__(self, api, proc):
        import threading
        self._api, self._proc = api, proc
        self._verified = threading.Event()

    def mark_verified(self) -> None:
        self._verified.set()

    @property
    def verified(self) -> bool:
        return self._verified.is_set()

    def __getattr__(self, name):
        fn = getattr(self._api, name)

        def call(*a, **k):
            import httpx
            if self._proc.poll() is not None:
                raise httpx.ConnectError("the local server has stopped")
            if name not in self.UNGUARDED and not self._verified.is_set():
                raise httpx.ConnectError("the local server hasn't proved it's ours yet")
            return fn(*a, **k)
        return call
