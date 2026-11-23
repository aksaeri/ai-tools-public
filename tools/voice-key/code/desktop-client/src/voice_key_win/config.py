import json
import os
from pathlib import Path

DEFAULTS = {
    "endpoint": "http://127.0.0.1:8093",
    "hotkey": "ctrl+shift+;",
    "device_name": None,
    "sounds": True,
    "notifications": True,
    "show_window": True,  # the recording window: level, time, time left
    # Safety stop. 5 min cut long dictations off mid-thought; Groq takes
    # about 20 min of this FLAC, so 10 min is headroom, not a server limit.
    "max_recording_seconds": 600,
    "health_poll_seconds": 30,
    "request_timeout_seconds": 120,
    "queue_max_attempts": 10,
    "sound_events": {},
    # Pause between putting the raw and the cleaned transcript on the
    # clipboard. Windows clipboard history (Win+V) records a change only if
    # the text is still there when its background service gets round to
    # reading it; at 0.15 s the raw entry went missing (backlog §7).
    "clipboard_gap_seconds": 0.3,
}

# Earlier defaults. config.json holds every key (it is written in full on
# first run and on each tray change), so a changed default never reaches an
# existing install by itself. A saved value equal to the old default is
# taken as "never chosen" and moves to the new one.
_OLD_DEFAULTS = {"max_recording_seconds": 300, "clipboard_gap_seconds": 1.0}

# device_name is str-or-None; everything else must match the default's type.
_NULLABLE = {"device_name"}

# durations/limits/counts that are meaningless at zero or below
_POSITIVE = {"max_recording_seconds", "health_poll_seconds",
             "request_timeout_seconds", "queue_max_attempts",
             "clipboard_gap_seconds"}


def home() -> Path:
    override = os.environ.get("VOICE_KEY_HOME")
    if override:
        return Path(override)
    return Path(os.environ["APPDATA"]) / "voice-key-win"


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
    cfg = dict(raw)  # unknown keys survive
    for key, default in DEFAULTS.items():
        if key not in raw:
            cfg[key] = default
            continue
        val = raw[key]
        if key in _OLD_DEFAULTS and val == _OLD_DEFAULTS[key] and not isinstance(val, bool):
            logger.info("config %s=%r was the old default; now %r", key, val, default)
            cfg[key] = default
            continue
        if key in _NULLABLE:
            ok = val is None or isinstance(val, str)
        else:
            # a float setting also takes a whole number ("2" seconds);
            # bools never pass for numbers, nor numbers for bools
            want = (int, float) if isinstance(default, float) else type(default)
            ok = (
                isinstance(val, want)
                and not (isinstance(default, bool) ^ isinstance(val, bool))
            )
            if ok and key in _POSITIVE and val <= 0:
                ok = False
        if not ok:
            logger.warning("config %s=%r invalid; using default %r", key, val, default)
            cfg[key] = default

    # sound_events: validate each event's override shape, dropping anything
    # that isn't the canonical list-of-actions or the {"beep": ...}/{"file":
    # ...} shorthand (sounds.resolve() normalizes the shorthand; garbage
    # here would otherwise only surface much later, as a silent no-op sound)
    events = cfg.get("sound_events")
    if isinstance(events, dict):
        for ev_key, ev_val in list(events.items()):
            if not isinstance(ev_val, (list, dict)):
                logger.warning("sound_events.%s=%r invalid; dropping", ev_key, ev_val)
                del events[ev_key]

    if not path.exists():
        save(path, cfg)
    return cfg


def save(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
