# Device names are real ones from the Windows test PC's WASAPI enumeration (2026-09-09).
import threading
import time

import pytest
from voice_key_win.recorder import match_device, default_input_index

DEVICES = [
    {"name": "Desk Webcam Microphone (8- Desk Webcam Audio)",
     "max_input_channels": 2, "index": 14},
    {"name": "Microphone Array (AMD Audio Device)",
     "max_input_channels": 2, "index": 15},
    {"name": "Speakers (Realtek(R) Audio)",
     "max_input_channels": 0, "index": 16},
]

def test_none_means_default():
    assert match_device(DEVICES, None) is None

def test_exact_match():
    assert match_device(DEVICES, "Desk Webcam Microphone (8- Desk Webcam Audio)") == 14

def test_base_name_match_survives_usb_replug_renumbering():
    # after a replug Windows hands out "(9- ...)"; the stored name still matches
    assert match_device(DEVICES, "Desk Webcam Microphone (9- Desk Webcam Audio)") == 14

def test_base_name_match_survives_host_api_spelling():
    # WDM-KS spells the same mic without the enumeration prefix
    assert match_device(DEVICES, "Desk Webcam Microphone (Desk Webcam Audio)") == 14

def test_output_only_never_matches():
    with pytest.raises(LookupError):
        match_device(DEVICES, "Speakers (Realtek(R) Audio)")

def test_missing_raises():
    with pytest.raises(LookupError):
        match_device(DEVICES, "Headset That Left")

def test_default_input_resolves_through_host_api():
    hostapis = [{"name": "MME", "default_input_device": 1},
                {"name": "Windows WASAPI", "default_input_device": 14}]
    assert default_input_index(hostapis, 1) == 14

def test_default_input_none_when_no_api_or_no_device():
    assert default_input_index([], None) is None
    assert default_input_index([{"name": "Windows WASAPI", "default_input_device": -1}], 0) is None


def test_refresh_portaudio_order_and_failure_isolation():
    from voice_key_win.recorder import _refresh_portaudio

    calls = []

    class SD:
        def _terminate(self):
            calls.append("terminate")
        def _initialize(self):
            calls.append("initialize")

    _refresh_portaudio(SD())
    assert calls == ["terminate", "initialize"]

    class BadTerminate:
        def _terminate(self):
            raise RuntimeError("boom")
        def _initialize(self):
            calls.append("init-after-bad-terminate")

    _refresh_portaudio(BadTerminate())  # must not raise, must still init
    assert calls[-1] == "init-after-bad-terminate"


class _FakeSD:
    def __init__(self):
        self.calls = []

    def InputStream(self, **kw):
        self.calls.append(("open", kw))
        sd = self

        class S:
            def close(self):
                sd.calls.append(("close",))

            def start(self):
                sd.calls.append(("start",))
        return S()


def test_warm_up_opens_the_mic_without_starting_it():
    from voice_key_win.recorder import Recorder
    sd = _FakeSD()
    took = Recorder().warm_up(sd)
    assert isinstance(took, float)
    assert [c[0] for c in sd.calls] == ["open", "close"], "never started: nothing recorded"


def test_warm_up_skips_while_recording_or_while_start_holds_the_lock():
    from voice_key_win.recorder import Recorder
    sd = _FakeSD()
    r = Recorder()
    r._stream = object()
    assert r.warm_up(sd) is None
    r._stream = None
    with r._lock:
        assert r.warm_up(sd) is None
    assert sd.calls == []


class _HangingStream:
    def __init__(self, hang_stop=True):
        self.hang_stop = hang_stop
        self.closed = False

    def stop(self):
        if self.hang_stop:
            threading.Event().wait()          # CoreAudio's deadlock, 4 Dec 2026

    def close(self):
        self.closed = True


def test_a_stop_that_hangs_gives_back_the_audio_and_marks_the_recorder_stuck(monkeypatch):
    import numpy as np
    from voice_key_win import recorder as rec
    monkeypatch.setattr(rec, "AUDIO_TIMEOUT_S", 0.2)
    r = rec.Recorder()
    r._stream = _HangingStream()
    r._blocks = [np.ones((1600, 1), dtype=np.int16), np.ones((1600, 1), dtype=np.int16)]
    t = time.monotonic()
    pcm = r.stop()
    assert time.monotonic() - t < 1.0, "stop must not wait for the hung device"
    assert len(pcm) == 3200 and r.stuck
    with pytest.raises(rec.AudioStuck):
        r.start(None)
    assert r.warm_up(_FakeSD()) is None, "no more audio calls once stuck"


def test_a_normal_stop_is_not_stuck():
    import numpy as np
    from voice_key_win import recorder as rec
    r = rec.Recorder()
    s = _HangingStream(hang_stop=False)
    r._stream = s
    r._blocks = [np.ones((10, 1), dtype=np.int16)]
    assert len(r.stop()) == 10 and not r.stuck and s.closed and r._stream is None
