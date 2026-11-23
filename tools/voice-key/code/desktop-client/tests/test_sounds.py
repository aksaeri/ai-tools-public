from voice_key_win.sounds import DEFAULT_EVENTS, SoundPlayer, resolve

def test_defaults_cover_all_events():
    assert set(DEFAULT_EVENTS) == {
        "record_start", "record_stop", "cleaned_ready",
        "recovered", "autostop", "error", "cap_warning",
    }
    assert DEFAULT_EVENTS["recovered"] == [["beep", 1047, 60], ["beep", 1319, 60]]

def test_resolve_override_wins():
    acts = resolve("error", {"error": [["file", "sounds/error.wav"]]})
    assert acts == [["file", "sounds/error.wav"]]
    assert resolve("error", {}) == [["beep", 300, 250]]

def test_player_calls_backend_in_order():
    calls = []
    p = SoundPlayer({}, enabled_fn=lambda: True, backend=lambda *a: calls.append(a))
    p.play("recovered")
    assert calls == [("beep", 1047, 60), ("beep", 1319, 60)]

def test_player_disabled_is_silent():
    calls = []
    p = SoundPlayer({}, enabled_fn=lambda: False, backend=lambda *a: calls.append(a))
    p.play("error")
    assert calls == []

def test_unknown_event_is_silent_not_fatal():
    p = SoundPlayer({}, enabled_fn=lambda: True, backend=lambda *a: 1 / 0)
    p.play("no_such_event")  # must not raise

def test_resolve_shorthand_beep():
    assert resolve("error", {"error": {"beep": [500, 100]}}) == [["beep", 500, 100]]

def test_resolve_shorthand_file():
    assert resolve("error", {"error": {"file": "x.wav"}}) == [["file", "x.wav"]]

def test_resolve_empty_override_silences():
    assert resolve("error", {"error": []}) == []

def test_resolve_malformed_beep_shorthand_silences_not_raises():
    assert resolve("error", {"error": {"beep": 500}}) == []
    assert resolve("error", {"error": {"beep": [500]}}) == []

def test_player_swallows_a_bad_action_shape():
    calls = []
    def backend(*a):
        calls.append(a)
        raise RuntimeError("malformed action")
    p = SoundPlayer({"error": [["beep", 500, 100]]}, enabled_fn=lambda: True, backend=backend)
    p.play("error")  # must not raise
    assert calls == [("beep", 500, 100)]


def test_default_core_events_are_the_whispering_files():
    assert DEFAULT_EVENTS["record_start"] == [["file", "sounds/record-start.wav"]]
    assert DEFAULT_EVENTS["cleaned_ready"] == [["file", "sounds/raw-ready.wav"]]
    assert "raw_ready" not in DEFAULT_EVENTS  # one chime per dictation
    # no Whispering equivalent: these stay synthesized
    assert DEFAULT_EVENTS["error"] == [["beep", 300, 250]]
    assert DEFAULT_EVENTS["autostop"] == [["beep", 500, 200]]


def test_sound_path_resolves_against_repo_root_and_files_exist():
    from voice_key_win.sounds import sound_path

    for ev in ("record_start", "record_stop", "cleaned_ready"):
        rel = DEFAULT_EVENTS[ev][0][1]
        p = sound_path(rel)
        assert p.is_absolute() and p.exists(), f"{ev}: {p}"
    # platform-neutral absolute-passthrough: "/abs/x.wav" is only absolute
    # on POSIX (Windows anchors it to the current drive), so build one
    from pathlib import Path
    abs_p = Path.cwd() / "x.wav"
    assert sound_path(str(abs_p)) == abs_p


def test_serialized_player_plays_in_order_without_blocking_caller():
    import time
    calls = []

    def slow_backend(*a):
        time.sleep(0.02)
        calls.append(a)

    p = SoundPlayer({}, enabled_fn=lambda: True, backend=slow_backend, serialize=True)
    t0 = time.perf_counter()
    p.play("record_stop")
    p.play("record_start")
    p.play("cleaned_ready")
    assert time.perf_counter() - t0 < 0.015   # play() never waits on audio
    p._queue.join()
    expected = [tuple(a) for ev in ("record_stop", "record_start", "cleaned_ready")
                for a in DEFAULT_EVENTS[ev]]
    assert calls == expected


def test_injected_backend_defaults_to_inline_play():
    calls = []
    p = SoundPlayer({}, enabled_fn=lambda: True, backend=lambda *a: calls.append(a))
    p.play("error")
    assert calls == [("beep", 300, 250)]      # synchronous: no join needed
