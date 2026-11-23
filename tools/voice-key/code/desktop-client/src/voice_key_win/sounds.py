# The core events ship the Whispering sounds the user already knows (see
# sounds/PROVENANCE.md); error/autostop/recovered keep synthesized beeps
# until designed replacements exist. Config overrides win either way.
# Only one chime marks a finished dictation: cleaned_ready, with the bell
# that used to mark the raw text (he kept the first of the two, 2026-10-16).
DEFAULT_EVENTS = {
    "record_start": [["file", "sounds/record-start.wav"]],
    "record_stop": [["file", "sounds/record-stop.wav"]],
    "cleaned_ready": [["file", "sounds/raw-ready.wav"]],
    "recovered": [["beep", 1047, 60], ["beep", 1319, 60]],
    "autostop": [["beep", 500, 200]],
    "cap_warning": [["beep", 1175, 90]],  # short and high: 15, 10, 5 s left
    "error": [["beep", 300, 250]],
}

_MISSING = object()


def _normalize(value):
    # shorthand forms -> canonical list-of-actions; validated here (not just
    # in play()'s per-action guard), since this runs in the for-header,
    # outside that guard — a malformed shape must resolve to silence, not
    # raise out of resolve() before a single action is ever reached
    if isinstance(value, dict):
        beep = value.get("beep")
        if isinstance(beep, (list, tuple)) and len(beep) == 2:
            return [["beep", beep[0], beep[1]]]
        f = value.get("file")
        if isinstance(f, str):
            return [["file", f]]
        return []
    return value if isinstance(value, list) else []


def resolve(event: str, overrides: dict) -> list:
    # a sentinel default, not `or`, so an explicit [] override silences the
    # event instead of falling through to the default (a falsy [] would
    # otherwise be indistinguishable from "no override set")
    val = overrides.get(event, _MISSING)
    if val is not _MISSING:
        return _normalize(val)
    return DEFAULT_EVENTS.get(event) or []


def sound_path(path: str):
    """Resolve a relative sound path against the repo root, not the CWD.

    run.vbs sets the CWD to the repo root, but a console launch from
    elsewhere would otherwise fail silently (PlaySound returns FALSE on a
    missing file and the play() guard swallows it into silence).
    """
    from pathlib import Path

    p = Path(path)
    if p.is_absolute():
        return p
    return Path(__file__).resolve().parents[2] / p


def _winsound_backend(kind: str, *args) -> None:
    import winsound

    if kind == "beep":
        winsound.Beep(int(args[0]), int(args[1]))
    elif kind == "file":
        # Synchronous on purpose: SND_ASYNC lets any new PlaySound cancel the
        # one still playing, and transcription is now fast enough (~0.5s) that
        # the raw-ready chime was cutting off the record-stop blip mid-ring.
        # The player's worker thread provides the asynchrony; each cue plays
        # to completion, in order.
        winsound.PlaySound(str(sound_path(args[0])), winsound.SND_FILENAME)


class SoundPlayer:
    def __init__(self, overrides: dict, enabled_fn, backend=None, serialize=None):
        self.overrides = overrides
        self.enabled_fn = enabled_fn
        self.backend = backend or _winsound_backend
        # Serialized by default in production (backend=None): cues queue on a
        # worker thread and each plays to completion, so a fast transcription
        # cannot cut an earlier cue off. Tests inject a backend and default
        # to inline play so their assertions stay deterministic.
        if serialize is None:
            serialize = backend is None
        self._queue = None
        if serialize:
            import queue as _queue
            import threading

            self._queue = _queue.Queue()
            threading.Thread(target=self._worker, daemon=True, name="sounds").start()

    def _play_actions(self, actions) -> None:
        for action in actions:
            try:
                self.backend(action[0], *action[1:])
            except Exception:
                # a bad sound (malformed action, missing file, ...) must
                # never raise — defense in depth alongside the C1 guards
                pass

    def _worker(self) -> None:
        while True:
            self._play_actions(self._queue.get())
            self._queue.task_done()

    def play(self, event: str) -> None:
        if not self.enabled_fn():
            return
        actions = resolve(event, self.overrides)
        if not actions:
            return
        if self._queue is not None:
            self._queue.put(actions)  # returns instantly; worker serializes
        else:
            self._play_actions(actions)
