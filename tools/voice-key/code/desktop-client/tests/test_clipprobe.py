from voice_key_win import clipprobe


def test_probe_writes_labelled_pairs_with_each_gap():
    log = []
    ok = clipprobe.run(
        clipboard_fn=lambda t: log.append(t) or True,
        sleep_fn=lambda s: log.append(s),
        gaps_ms=(150, 1000), settle_s=3.0, say=lambda m: None,
    )
    assert ok
    assert log == [
        "probe 150 ms: first", 0.15, "probe 150 ms: second", 3.0,
        "probe 1000 ms: first", 1.0, "probe 1000 ms: second", 3.0,
    ]


def test_probe_stops_when_clipboard_busy():
    writes, said = [], []
    ok = clipprobe.run(
        clipboard_fn=lambda t: writes.append(t) and False,
        sleep_fn=lambda s: None, gaps_ms=(150, 1000), say=said.append,
    )
    assert not ok and writes == ["probe 150 ms: first"]
    assert "busy" in said[-1]


def test_main_refuses_off_windows(monkeypatch):
    monkeypatch.setattr(clipprobe.sys, "platform", "linux")
    assert clipprobe.main() == 1
