import json
import logging
import numpy as np
import pytest
from voice_key_win.app import VoiceKeyApp
from voice_key_win.client import TranscribeError, TranscribeResult
from voice_key_win.queuestore import RetryQueue

class FakeRecorder:
    def __init__(self):
        self.running = False
        self.elapsed = 1.0
    def start(self, device_name):
        self.running = True
        return device_name or "default"
    def stop(self):
        self.running = False
        return (np.ones(16000) * 100).astype(np.int16)
    def seconds(self):
        return self.elapsed

def ok_result(raw="hello world", cleaned="Hello world."):
    return TranscribeResult("id1", raw, cleaned, 0.2, 0.3, None, 100)

@pytest.fixture()
def rig(tmp_path):
    events, clips = [], []
    app = VoiceKeyApp(
        cfg={"device_name": None, "max_recording_seconds": 300,
             "sound_events": {}, "sounds": True, "notifications": True,
             "endpoint": "http://x/voice", "request_timeout_seconds": 5,
             "queue_max_attempts": 10},
        logger=logging.getLogger("test"),
        recorder=FakeRecorder(),
        player=type("P", (), {"play": staticmethod(lambda e: events.append(e))})(),
        clipboard_fn=lambda t: clips.append(t) or True,
        transcribe_fn=lambda *a, **k: ok_result(),
        healthz_fn=lambda *a, **k: True,
        queue=RetryQueue(tmp_path / "queue"),
        clipboard_gap_s=0,
        run_async=False,          # workers run inline so tests are deterministic
    )
    return app, events, clips

def test_full_dictation_cycle(rig):
    app, events, clips = rig
    app.on_hotkey()
    assert app.state == "recording" and "record_start" in events
    app.on_hotkey()
    assert app.state == "idle"
    assert clips == ["hello world", "Hello world."]
    assert events[-1] == "cleaned_ready" and "raw_ready" not in events  # one chime

def test_identical_raw_cleaned_single_write(rig):
    app, events, clips = rig
    app.transcribe_fn = lambda *a, **k: ok_result("same", "same")
    app.on_hotkey(); app.on_hotkey()
    assert clips == ["same"] and events[-1] == "cleaned_ready"

def test_retryable_failure_queues(rig):
    app, events, clips = rig
    app.transcribe_fn = _raise(TranscribeError(500, "boom"))
    app.on_hotkey(); app.on_hotkey()
    assert app.queue.count() == 1 and "error" in events and clips == []

def test_non_retryable_lands_in_failed(rig):
    app, events, clips = rig
    app.transcribe_fn = _raise(TranscribeError(400, "empty body"))
    app.on_hotkey(); app.on_hotkey()
    assert app.queue.count() == 0
    assert len(list((app.queue.failed).glob("*.flac"))) == 1

def test_drain_recovers_to_clipboard(rig):
    app, events, clips = rig
    app.transcribe_fn = _raise(TranscribeError(None, "refused"))
    app.on_hotkey(); app.on_hotkey()
    assert app.queue.count() == 1
    app.transcribe_fn = lambda *a, **k: ok_result("queued text", "Queued text.")
    app.request_drain()
    assert app.queue.count() == 0
    assert clips[-2:] == ["queued text", "Queued text."] and events[-1] == "recovered"

def test_health_transition_triggers_drain(rig):
    app, events, clips = rig
    drained = []
    app.request_drain = lambda: drained.append(1)
    app.healthy = False
    app.on_health(True)
    assert drained == [1]
    app.on_health(True)      # healthy→healthy: no second drain
    assert drained == [1]

def test_capture_failure_never_kills_the_listener(rig):
    app, events, clips = rig
    def boom(name):
        raise RuntimeError("PortAudio device lost")
    app.recorder.start = boom
    app.on_hotkey()          # must not raise — a raise would kill the pump
    assert app.state == "idle" and "error" in events

def test_empty_recording_never_posts(rig):
    app, events, clips = rig
    app.recorder.stop = lambda: __import__("numpy").zeros(0, dtype="int16")
    posted = []
    app.transcribe_fn = lambda *a, **k: posted.append(1)
    app.on_hotkey(); app.on_hotkey()
    assert app.state == "idle" and posted == [] and clips == []
    assert "error" in events and app.queue.count() == 0

def test_hotkey_ignored_while_transcribing(rig):
    app, events, clips = rig
    app.state = "transcribing"
    app.on_hotkey()
    assert app.state == "transcribing"

def test_autostop_triggers_when_recording_exceeds_limit(rig):
    # T1
    app, events, clips = rig
    app.cfg["max_recording_seconds"] = 0   # FakeRecorder.seconds() == 1.0 always exceeds it
    app.on_hotkey()
    assert app.state == "recording"
    app.autostop_check()
    assert app.state == "idle"
    assert "autostop" in events and "record_stop" not in events
    assert clips == ["hello world", "Hello world."]

def test_cap_warning_beeps_at_15_10_and_5_seconds_left(rig):
    app, events, clips = rig
    app.cfg["max_recording_seconds"] = 600
    app.on_hotkey()
    beeps = []
    for t in (580, 584.9, 585, 586, 590, 593, 595, 599):
        app.recorder.elapsed = t
        app.autostop_check()
        beeps.append(events.count("cap_warning"))
    assert beeps == [0, 0, 1, 1, 2, 2, 3, 3]
    assert app.state == "recording"
    app.recorder.elapsed = 600
    app.autostop_check()
    assert events.count("cap_warning") == 3 and "autostop" in events

def test_cap_warning_one_beep_when_a_slow_tick_crosses_two_marks(rig):
    app, events, clips = rig
    app.cfg["max_recording_seconds"] = 600
    app.on_hotkey()
    app.recorder.elapsed = 592   # 8 s left: past both the 15 s and 10 s marks
    app.autostop_check()
    assert events.count("cap_warning") == 1

def test_cap_warnings_rearm_for_the_next_recording(rig):
    app, events, clips = rig
    app.cfg["max_recording_seconds"] = 600
    app.on_hotkey()
    app.recorder.elapsed = 586
    app.autostop_check()
    app.on_hotkey()                # stop by hand
    app.recorder.elapsed = 1.0
    app.on_hotkey()                # next recording
    app.recorder.elapsed = 586
    app.autostop_check()
    assert events.count("cap_warning") == 2

def test_lookup_error_falls_back_to_default_device(rig):
    # T2
    app, events, clips = rig
    app.cfg["device_name"] = "Missing Mic"
    notifications = []
    app.notify_fn = lambda title, body: notifications.append((title, body))
    calls = []
    def start(name):
        calls.append(name)
        if len(calls) == 1:
            raise LookupError("saved device not found")
        return "default"
    app.recorder.start = start
    app.on_hotkey()
    assert app.state == "recording"
    assert calls == ["Missing Mic", None]
    assert "error" in events
    assert notifications
    assert app.device_label == "default"

def test_drain_stops_on_retryable_continues_past_non_retryable(rig):
    # T3
    app, events, clips = rig
    e1 = app.queue.add(b"clip1", "mic")
    e2 = app.queue.add(b"clip2", "mic")

    app.transcribe_fn = _raise(TranscribeError(500, "boom"))
    app.request_drain()
    assert app.queue.count() == 2  # nothing resolved or moved to failed/ yet
    meta1 = json.loads(e1.meta_path.read_text())
    meta2 = json.loads(e2.meta_path.read_text())
    assert meta1["attempts"] == 1
    assert meta2["attempts"] == 0  # drain stopped after the first, retryable failure

    app.transcribe_fn = _raise(TranscribeError(400, "empty body"))
    app.request_drain()
    assert app.queue.count() == 0  # both now moved to failed/
    assert len(list(app.queue.failed.glob("*.flac"))) == 2  # drain continued past the first

def test_clipboard_failure_surfaces_error_and_skips_chime(rig):
    # T4
    app, events, clips = rig
    app.clipboard_fn = lambda t: False
    app.on_hotkey(); app.on_hotkey()
    assert "error" in events
    assert "raw_ready" not in events and "cleaned_ready" not in events

def test_double_drain_guard(rig):
    # T5
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    calls = []
    def reentrant_transcribe(*a, **k):
        calls.append(1)
        app.request_drain()  # re-entrant call while the drain lock is held
        return ok_result("queued text", "Queued text.")
    app.transcribe_fn = reentrant_transcribe
    app.request_drain()
    assert calls == [1]  # the inner call returned immediately, no second attempt
    assert clips == ["queued text", "Queued text."]  # only one drain wrote to clipboard

def test_empty_transcript_live_path_skips_clipboard(rig):
    app, events, clips = rig
    app.transcribe_fn = lambda *a, **k: TranscribeResult("id2", "", "", 0.1, 0.0, None, 50)
    app.on_hotkey(); app.on_hotkey()
    assert clips == []
    assert "error" in events
    assert "raw_ready" not in events and "cleaned_ready" not in events

def test_empty_transcript_drain_is_terminal(rig):
    # The audio is fixed, so a clip that came back empty once comes back
    # empty every time: retrying it forever only re-uploads it (two clips
    # reached 15 attempts on the Windows test PC, 2026-11). It goes to failed/, audio kept.
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.transcribe_fn = lambda *a, **k: TranscribeResult("id3", "", "", 0.1, 0.0, None, 50)
    app.request_drain()
    assert app.queue.count() == 0
    assert len(list(app.queue.failed.glob("*.flac"))) == 1
    meta = json.loads(next(app.queue.failed.glob("*.json")).read_text())
    assert meta["last_error"] == "empty transcript"
    assert "recovered" not in events
    assert clips == []

def test_empty_transcript_drain_continues_to_next_clip(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.queue.add(b"clip2", "mic")
    results = iter([TranscribeResult("a", "", "", 0.1, 0.0, None, 50), ok_result()])
    app.transcribe_fn = lambda *a, **k: next(results)
    app.request_drain()
    assert app.queue.count() == 0
    assert clips == ["hello world", "Hello world."]
    assert "recovered" in events

def test_empty_transcript_drain_is_logged(rig, caplog):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.transcribe_fn = lambda *a, **k: TranscribeResult("id3", "", "", 0.1, 0.0, None, 50)
    with caplog.at_level(logging.INFO, logger="test"):
        app.request_drain()
    assert any("no speech" in r.getMessage() for r in caplog.records)

def _notes(app):
    got = []
    app.notify_fn = lambda title, body: got.append(body)
    return got

def test_menu_retry_with_nothing_queued_says_so(rig):
    app, events, clips = rig
    notes = _notes(app)
    app.request_drain(include_exhausted=True, from_menu=True)
    assert notes == ["Nothing queued"]

def test_menu_retry_of_no_speech_clips_says_so(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.queue.add(b"clip2", "mic")
    notes = _notes(app)
    app.transcribe_fn = lambda *a, **k: TranscribeResult("id3", "", "", 0.1, 0.0, None, 50)
    app.request_drain(include_exhausted=True, from_menu=True)
    assert notes == ["No speech in 2 queued clips; moved to failed"]
    assert "error" in events

def test_menu_retry_while_server_down_says_so(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    notes = _notes(app)
    app.transcribe_fn = _raise(TranscribeError(None, "refused"))
    app.request_drain(include_exhausted=True, from_menu=True)
    assert notes == ["Server unreachable; 1 clip still queued"]

def test_menu_retry_that_recovers_adds_no_summary(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    notes = _notes(app)
    app.request_drain(include_exhausted=True, from_menu=True)
    assert notes == ["Recovered queued clip (1 of 1)"]

def test_menu_retry_of_rejected_and_silent_clips_says_both(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.queue.add(b"clip2", "mic")
    notes = _notes(app)
    outcomes = iter([TranscribeError(400, "bad audio"), TranscribeResult("x", "", "", 0.1, 0.0, None, 50)])
    def fn(*a, **k):
        o = next(outcomes)
        if isinstance(o, Exception):
            raise o
        return o
    app.transcribe_fn = fn
    app.request_drain(include_exhausted=True, from_menu=True)
    assert notes == ["No speech in 1 queued clip; 1 queued clip rejected by the server; moved to failed"]

def test_menu_retry_clipboard_failure_has_no_extra_summary(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    notes = _notes(app)
    app.clipboard_fn = lambda t: False
    app.request_drain(include_exhausted=True, from_menu=True)
    assert len(notes) == 2 and all("Clipboard busy" in n for n in notes)  # raw + cleaned writes, no summary

def test_automatic_drain_stays_quiet_when_nothing_recovered(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    notes = _notes(app)
    app.transcribe_fn = _raise(TranscribeError(None, "refused"))
    app.request_drain()
    assert notes == []

def test_drain_generic_exception_marks_retryable_and_stops(rig):
    app, events, clips = rig
    app.queue.add(b"clip1", "mic")
    app.queue.add(b"clip2", "mic")
    app.transcribe_fn = _raise(ValueError("boom"))
    app.request_drain()  # run_async=False -> runs inline, must not propagate
    assert app.queue.count() == 2
    metas = [json.loads(p.read_text()) for p in sorted(app.queue.root.glob("*.json"))]
    assert metas[0]["attempts"] == 1 and metas[0]["last_error"] == "boom"
    assert metas[1]["attempts"] == 0  # drain stopped after the first

def test_on_hotkey_exception_guard(rig):
    app, events, clips = rig
    def boom(event):
        raise RuntimeError("sound backend exploded")
    app.player.play = boom
    app.on_hotkey()  # must not raise — caught by the pump-death guard

def test_cleanup_warning_surfaced_and_truncated(rig):
    app, events, clips = rig
    notifications = []
    app.notify_fn = lambda title, body: notifications.append(body)
    warning = "w" * 500
    app.transcribe_fn = lambda *a, **k: TranscribeResult(
        "id4", "hello", "Hello.", 0.1, 0.1, warning, 100)
    app.on_hotkey(); app.on_hotkey()
    assert notifications
    body = notifications[-1]
    assert "cleanup" in body
    assert len(body) <= 200

def _raise(err):
    def f(*a, **k):
        raise err
    return f


def test_observability_log_lines(rig, caplog):
    import logging
    app, events, clips = rig
    with caplog.at_level(logging.INFO, logger="test"):
        app.on_hotkey()                       # start
        app.healthy = True
        app.on_health(False)                  # flip to unreachable
        app.on_health(False)                  # no flip — must not log again
        app.on_health(True)                   # flip back (also triggers drain)
        app.on_hotkey()                       # stop
    text = caplog.text
    assert "recording started mic=" in text
    assert text.count("health: unreachable") == 1
    assert "health: ok" in text


def test_toast_trims_at_word_boundary_with_ellipsis(rig):
    app, events, clips = rig
    short = "testing, testing, one two three"
    assert app._toast(short) == short          # untouched, no ellipsis
    long = ("word " * 60).strip()              # 299 chars of clean words
    out = app._toast(long)
    assert out.endswith("…") and len(out) <= 200
    assert not out[:-1].rstrip().endswith("wor")   # never mid-word
    assert out[:-1].rstrip().split(" ")[-1] == "word"
    unbroken = "x" * 300                       # no whitespace: hard cut survives
    out = app._toast(unbroken)
    assert out.endswith("…") and len(out) <= 200


def test_preflight_failure_logs_the_unreachable_transition(rig, caplog):
    import logging
    app, events, clips = rig
    app.healthz_fn = lambda *a, **k: False
    with caplog.at_level(logging.INFO, logger="test"):
        app.on_hotkey()          # start recording; preflight runs inline
    assert app.state == "recording"      # unhealthy preflight never blocks recording
    assert "health: unreachable" in caplog.text
    assert "error" in events

def _record_sleeps(monkeypatch, clips):
    # time.sleep inside app.py logs into the same list as the clipboard
    # writes, so a test can assert where the gap falls in the sequence
    import voice_key_win.app as app_mod
    monkeypatch.setattr(app_mod.time, "sleep", lambda s: clips.append(("sleep", s)))

def test_clipboard_gap_sits_between_raw_and_cleaned(rig, monkeypatch):
    # Windows clipboard history (Win+V) reads the clipboard asynchronously
    # after each change; the raw entry only survives if it stays put long
    # enough for the history service to read it (backlog §7)
    app, events, clips = rig
    app.clipboard_gap_s = 1.0
    _record_sleeps(monkeypatch, clips)
    app.on_hotkey(); app.on_hotkey()
    assert clips == ["hello world", ("sleep", 1.0), "Hello world."]

def test_clipboard_gap_applies_on_drain_too(rig, monkeypatch):
    app, events, clips = rig
    app.clipboard_gap_s = 1.0
    app.queue.add(b"clip1", "mic")
    app.transcribe_fn = lambda *a, **k: ok_result("queued text", "Queued text.")
    _record_sleeps(monkeypatch, clips)
    app.request_drain()
    assert clips == ["queued text", ("sleep", 1.0), "Queued text."]

def test_no_gap_when_raw_equals_cleaned(rig, monkeypatch):
    app, events, clips = rig
    app.clipboard_gap_s = 1.0
    app.transcribe_fn = lambda *a, **k: ok_result("same", "same")
    _record_sleeps(monkeypatch, clips)
    app.on_hotkey(); app.on_hotkey()
    assert clips == ["same"]

def test_default_clipboard_gap_matches_config_default():
    import inspect
    from voice_key_win import config
    default = inspect.signature(VoiceKeyApp).parameters["clipboard_gap_s"].default
    assert default == config.DEFAULTS["clipboard_gap_seconds"] == 0.3


def test_a_dictation_is_kept_in_recent(rig, tmp_path):
    from voice_key_win.recent import RecentStore
    app = rig[0]
    store = RecentStore(tmp_path / "recent.json")
    app.recent = store
    app.on_result(ok_result())
    assert store.items()[0]["text"] == "Hello world."


def test_a_stuck_audio_stop_still_transcribes_and_says_so(rig):
    app, events, clips = rig
    calls = []
    app.on_audio_stuck = lambda: calls.append("stuck")
    app.run_async = False
    app.on_hotkey()                     # start
    real_stop = app.recorder.stop

    def stop_and_hang():
        pcm = real_stop()
        app.recorder.stuck = True
        return pcm
    app.recorder.stop = stop_and_hang
    app.on_hotkey()                     # stop
    assert calls == ["stuck"]
    assert clips and clips[-1] == "Hello world.", "the dictation still lands"
