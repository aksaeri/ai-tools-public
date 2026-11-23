import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


@dataclass
class TranscribeResult:
    id: str
    raw: str
    cleaned: str
    stt_s: float
    cleanup_s: float
    cleanup_warning: str | None
    bytes: int


class TranscribeError(Exception):
    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.status is None or self.status >= 500 or self.status in (408, 429)


def transcribe(endpoint: str, flac_bytes: bytes, device_label: str, timeout: float) -> TranscribeResult:
    url = endpoint.rstrip("/") + "/transcribe"
    device = urllib.parse.quote(json.dumps({"label": device_label}))
    req = urllib.request.Request(
        url,
        data=flac_bytes,
        method="POST",
        headers={"Content-Type": "audio/flac", "X-Device-Info": device},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        try:
            detail = json.loads(err.read().decode("utf-8")).get("error", "")
        except Exception:
            detail = ""
        raise TranscribeError(err.code, detail or f"http {err.code}") from err
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise TranscribeError(None, str(getattr(err, "reason", err))) from err
    return TranscribeResult(
        id=doc.get("id", ""),
        raw=doc.get("raw", ""),
        cleaned=doc.get("cleaned", ""),
        stt_s=float(doc.get("stt_s") or 0),
        cleanup_s=float(doc.get("cleanup_s") or 0),
        cleanup_warning=doc.get("cleanup_warning"),
        bytes=int(doc.get("bytes") or 0),
    )


def healthz(endpoint: str, timeout: float = 3.0) -> bool:
    url = endpoint.rstrip("/") + "/healthz"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return bool(json.loads(resp.read().decode("utf-8")).get("ok"))
    except Exception:
        return False
