import numpy as np

from voice_key_win.overlay import Meter, fmt_time, model, origin, rms_dbfs, segments_for_dbfs


def test_recording_shows_time_so_far_and_the_meter():
    m = model("recording", 42.4, 600, 3)
    assert m == {"visible": True, "dot": "rec", "meter": 3, "text": "0:42", "tone": "normal"}


def test_last_30_seconds_show_time_left_in_amber():
    m = model("recording", 571.2, 600, 2)
    assert m["text"] == "0:29 left" and m["tone"] == "warn"
    assert model("recording", 569.9, 600, 2)["tone"] == "normal"   # 30.1 s left: not yet
    assert model("recording", 599.5, 600, 0)["text"] == "0:01 left"  # rounded up, never 0:00


def test_sending_hides_the_meter():
    m = model("transcribing", 0, 600, 4)
    assert m["visible"] and m["meter"] is None and m["text"] == "Sending…"


def test_idle_hides_the_window():
    assert model("idle", 0, 600, 0) == {"visible": False}


def test_fmt_time():
    assert [fmt_time(s) for s in (0, 9.9, 60, 599, -3)] == ["0:00", "0:09", "1:00", "9:59", "0:00"]


def test_origin_is_bottom_centre_above_the_taskbar():
    assert origin((0, 0, 1920, 1032), (168, 40)) == (876, 1032 - 40 - 16)
    assert origin((1920, 0, 3840, 1080), (168, 40))[0] == 1920 + 876   # second monitor work area


def test_levels():
    assert rms_dbfs(np.zeros(160, dtype=np.int16)) == -120.0
    assert rms_dbfs(np.zeros(0, dtype=np.int16)) == -120.0
    loud = (np.ones(160) * 16384).astype(np.int16)
    assert abs(rms_dbfs(loud) - (-6.02)) < 0.05
    assert segments_for_dbfs(-120) == 0 and segments_for_dbfs(-6) == 5


def test_meter_rises_at_once_and_falls_slowly():
    m = Meter(decay_s=0.3)
    assert m.update(-20.0, 0.0) == 5
    assert m.update(-120.0, 0.1) == 5     # no drop inside one decay step
    assert m.update(-120.0, 0.35) == 4    # one step down
    assert m.update(-120.0, 2.0) == 0
