import pytest

from muesli_win.capture import Recorder


class Chunker:
    def __init__(self, fail=False):
        self.fail, self.closed = fail, False

    def close(self):
        self.closed = True
        if self.fail:
            raise OSError("disk full")


def recorder(tmp_path, errors=None):
    r = Recorder(tmp_path, mic_name=None, call_name=None, chunk_seconds=60, on_level=None,
                 on_device_change=lambda *a: None, on_error=(errors if errors is not None else []).append)
    r._writer_done.set()                  # no writer thread in these tests
    return r


def test_stop_closes_both_chunkers_even_if_the_first_raises(tmp_path):
    r = recorder(tmp_path)
    r._chunkers = {"mic": Chunker(fail=True), "call": Chunker()}
    with pytest.raises(OSError):
        r.stop()
    assert r._chunkers["mic"].closed and r._chunkers["call"].closed


class FakeStream:
    def __init__(self):
        self.closed = False

    def stop_stream(self):
        pass

    def close(self):
        self.closed = True

    def is_active(self):
        return not self.closed


class FakePa:
    """pyaudiowpatch.PyAudio: opening a device index listed in `failing` raises."""
    instances: list = []
    failing: set = set()

    def __init__(self):
        self.terminated, self.streams = False, []
        FakePa.instances.append(self)

    def open(self, *, input_device_index, **kw):
        if input_device_index in FakePa.failing:
            raise OSError("Invalid device")
        s = FakeStream()
        self.streams.append(s)
        return s

    def terminate(self):
        self.terminated = True


MIC = {"name": "OBSBOT", "index": 1, "defaultSampleRate": 48000, "maxInputChannels": 1}
CALL = {"name": "Speakers [Loopback]", "index": 2, "defaultSampleRate": 48000, "maxInputChannels": 2}


@pytest.fixture
def pa(monkeypatch):
    import sys
    import types

    from muesli_win import capture
    FakePa.instances, FakePa.failing = [], set()
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", types.SimpleNamespace(PyAudio=FakePa, paInt16=8, paContinue=0))
    monkeypatch.setattr(capture, "find_mic", lambda p, name: MIC)
    monkeypatch.setattr(capture, "find_loopback", lambda p, name: CALL)
    monkeypatch.setattr(capture, "default_endpoint_ids", lambda: ("render-1", "capture-1"))
    return FakePa


def test_start_failing_on_the_call_side_closes_the_mic(tmp_path, pa):
    pa.failing = {CALL["index"]}
    r = recorder(tmp_path)
    with pytest.raises(OSError):
        r.start()
    p = pa.instances[0]
    assert [s.closed for s in p.streams] == [True] and p.terminated
    assert r._streams == {} and r._p is None


@pytest.fixture
def fast_retry(monkeypatch):
    from muesli_win import capture
    monkeypatch.setattr(capture, "REOPEN_RETRY_S", 0.01)
    monkeypatch.setattr(capture, "REOPEN_GIVE_UP_S", 0.1)


def test_reopen_keeps_the_mic_recording_when_only_the_call_side_stays_down(tmp_path, pa, fast_retry):
    errors = []
    r = recorder(tmp_path, errors)
    r._open_all()
    pa.failing = {CALL["index"]}
    r._reopen("test")
    assert errors == [] and len(pa.instances) > 2          # it retried before settling
    assert list(r._streams) == ["mic"] and not r._streams["mic"].closed and r._p is pa.instances[-1]


def test_reopen_comes_back_when_the_device_returns_within_the_window(tmp_path, pa, fast_retry):
    import threading
    errors = []
    r = recorder(tmp_path, errors)
    r._open_all()
    pa.failing = {MIC["index"], CALL["index"]}
    threading.Timer(0.03, pa.failing.clear).start()
    r._reopen("test")
    assert errors == [] and sorted(r._streams) == ["call", "mic"]


def test_reopen_stops_the_recording_when_the_mic_stays_down(tmp_path, pa, fast_retry):
    errors = []
    r = recorder(tmp_path, errors)
    r._open_all()
    pa.failing = {MIC["index"]}
    r._reopen("test")
    assert len(errors) == 1 and "reopen" in errors[0] and len(pa.instances) > 2
