import json
import os
import sys
from pathlib import Path

DEFAULTS = {
    "endpoint": "https://your-server.example/muesli",
    "hotkey_record": "ctrl+alt+r",
    "hotkey_pause": "ctrl+alt+p",
    "mic_name": None,       # None = follow the Windows default mic
    "call_name": None,      # None = follow the Windows default output (loopback)
    "widget_pos": None,     # [x, y] in physical pixels, None = bottom-right
    "silence_dbfs": -50.0,
    "warn_after_s": 120.0,
    "autostop_after_s": 900.0,
    "chunk_seconds": 60.0,
    "stop_confirm_s": 3.0,
    "status_poll_s": 30.0,
    "request_timeout_s": 30.0,
    "local_endpoint": "http://127.0.0.1:8108",   # the Mac's own muesli server, for recordings kept on the Mac
    "vault_dir": None,      # None = the default vault (mac/main.py); where the Mac's own server files confidential notes
    "local_only": sys.platform == "darwin",    # Mac only: no home server; every recording is transcribed and filed on the Mac
    "my_name": None,        # your name in the transcript; None = the server's default
}

_NULLABLE_STR = {"mic_name", "call_name", "vault_dir", "my_name"}

LOCAL_ONLY_ELSEWHERE = ("local_only is set in config.json, but recordings can only be kept on the machine on a Mac. "
                        "Set \"local_only\": false and an endpoint to use muesli here.")


def local_only_refusal(cfg: dict, platform: str = sys.platform) -> str | None:
    """Why muesli won't start: local_only promises nothing leaves the machine, and only the Mac
    can transcribe on the machine. Uploading instead would break that promise, so refuse."""
    return LOCAL_ONLY_ELSEWHERE if cfg.get("local_only") and platform != "darwin" else None
_POSITIVE = {"warn_after_s", "autostop_after_s", "chunk_seconds", "stop_confirm_s",
             "status_poll_s", "request_timeout_s"}


def _mac_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "muesli"


def home() -> Path:
    o = os.environ.get("MUESLI_HOME")
    if o:
        return Path(o)
    return _mac_dir() if sys.platform == "darwin" else Path(os.environ["APPDATA"]) / "muesli"


def data_dir() -> Path:
    o = os.environ.get("MUESLI_DATA")
    if o:
        return Path(o)
    return _mac_dir() if sys.platform == "darwin" else Path(os.environ["LOCALAPPDATA"]) / "muesli"


def _valid(key, val, default) -> bool:
    if key in _NULLABLE_STR:
        return val is None or isinstance(val, str)
    if key == "widget_pos":
        return val is None or (isinstance(val, list) and len(val) == 2
                               and all(isinstance(v, int) and not isinstance(v, bool) for v in val))
    if isinstance(default, bool):
        return isinstance(val, bool)
    if isinstance(default, float):
        ok = isinstance(val, (int, float)) and not isinstance(val, bool)
        return ok and (key not in _POSITIVE or val > 0)
    return isinstance(val, type(default))


def load(path: Path, logger) -> dict:
    raw = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("top level is not an object")
        except (ValueError, OSError) as err:
            logger.warning("config unreadable (%s); using defaults", err)
            raw = {}
    cfg = dict(raw)
    for key, default in DEFAULTS.items():
        if key not in raw:
            cfg[key] = default
        elif not _valid(key, raw[key], default):
            logger.warning("config %s=%r invalid; using default %r", key, raw[key], default)
            cfg[key] = default
    if not path.exists():
        save(path, cfg)
    return cfg


def save(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
