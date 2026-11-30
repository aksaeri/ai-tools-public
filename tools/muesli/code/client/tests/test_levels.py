import numpy as np

from muesli_win.levels import Meter, SilenceMonitor, rms_dbfs, segments_for_dbfs


def test_rms_dbfs():
    assert rms_dbfs(np.zeros(0, np.int16)) == -120.0
    assert rms_dbfs(np.zeros(480, np.int16)) == -120.0
    assert abs(rms_dbfs(np.full(480, 16384, np.int16)) - (-6.02)) < 0.05


def test_segments():
    assert segments_for_dbfs(-120) == 0
    assert segments_for_dbfs(-56) == 0
    assert segments_for_dbfs(-50) == 1      # faint but present: one segment, not zero
    assert segments_for_dbfs(-30) == 4
    assert segments_for_dbfs(-5) == 5


def test_meter_rises_fast_falls_slowly():
    m = Meter(decay_s=0.3)
    assert m.update(-5, 0.0) == 5
    assert m.update(-120, 0.2) == 5         # not yet one decay step
    assert m.update(-120, 0.35) == 4
    assert m.update(-120, 1.0) == 2
    assert m.update(-120, 5.0) == 0
    assert m.update(-30, 5.1) == 4


def feed_both(sm, t0, t1, mic_db, call_db, step=1.0):
    t = t0
    while t <= t1:
        sm.feed("mic", mic_db, t)
        sm.feed("call", call_db, t)
        t += step


def test_warns_when_call_silent_two_minutes_while_mic_active():
    sm = SilenceMonitor()
    feed_both(sm, 0, 119, -30, -120)
    assert sm.warning(119) is None
    feed_both(sm, 120, 125, -30, -120)
    assert sm.warning(125) == "call"
    sm.feed("call", -30, 126)
    assert sm.warning(126) is None


def test_no_warning_when_both_silent():
    sm = SilenceMonitor()
    feed_both(sm, 0, 300, -120, -120)
    assert sm.warning(300) is None


def test_mic_side_warning():
    sm = SilenceMonitor()
    feed_both(sm, 0, 130, -120, -30)
    assert sm.warning(130) == "mic"


def test_autostop_after_15_minutes_of_total_silence():
    sm = SilenceMonitor()
    feed_both(sm, 0, 10, -30, -30)
    feed_both(sm, 11, 909, -120, -120, step=10)
    assert not sm.should_autostop(909)
    feed_both(sm, 910, 912, -120, -120)
    assert sm.should_autostop(912)


def test_paused_time_counts_toward_neither_rule():
    sm = SilenceMonitor()
    feed_both(sm, 0, 10, -30, -30)
    sm.set_paused(True, 11)
    sm.set_paused(False, 2000)               # 33 min paused
    assert not sm.should_autostop(2000)
    assert sm.warning(2000) is None
    feed_both(sm, 2000, 2005, -30, -120)
    assert sm.warning(2005) is None          # only ~1 min of unpaused call silence
