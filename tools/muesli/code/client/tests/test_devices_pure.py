import numpy as np

from muesli_win.devices import (base_name, downmix_int16, is_handsfree, loopback_for, match_name,
                                reopen_action, reported_changes, should_reopen)


def test_base_name_drops_windows_numbering():
    assert base_name("OBSBOT Meet SE Microphone (8- OBSBOT Meet SE Audio)") == "OBSBOT Meet SE Microphone"


def test_match_name_exact_then_base():
    names = ["Microphone Array (AMD Audio Device)", "OBSBOT Meet SE Microphone (9- OBSBOT Meet SE Audio)"]
    assert match_name(names, "OBSBOT Meet SE Microphone (9- OBSBOT Meet SE Audio)") == names[1]
    assert match_name(names, "OBSBOT Meet SE Microphone (8- OBSBOT Meet SE Audio)") == names[1]
    assert match_name(names, "Jabra") is None
    assert match_name(names, None) is None


def test_loopback_for():
    lbs = ["Speakers (Realtek(R) Audio) [Loopback]", "Headphones (WH-1000XM4) [Loopback]"]
    assert loopback_for("Headphones (WH-1000XM4)", lbs) == lbs[1]
    assert loopback_for("HDMI", lbs) is None


def test_should_reopen_only_when_following_default_and_it_changed():
    assert should_reopen(True, "{a}", "{b}")
    assert not should_reopen(True, "{a}", "{a}")
    assert not should_reopen(False, "{a}", "{b}")
    assert not should_reopen(True, "{a}", None)      # lookup failed: keep what works


def test_downmix():
    stereo = np.array([100, 300, -100, -300], dtype="<i2").tobytes()
    assert downmix_int16(stereo, 2).tolist() == [200, -200]
    assert downmix_int16(np.array([5, 6], dtype="<i2").tobytes(), 1).tolist() == [5, 6]


def test_is_handsfree():
    assert is_handsfree("Headset (WH-1000XM4 Hands-Free AG Audio)")
    assert not is_handsfree("OBSBOT Meet SE Microphone (8- OBSBOT Meet SE Audio)")
    assert not is_handsfree(None)


def test_reopen_action_retries_for_30_s_then_stops_only_if_the_mic_is_down():
    assert reopen_action(set(), 0.0) == "done"
    assert reopen_action({"mic"}, 2.0) == "retry"
    assert reopen_action({"call"}, 28.0) == "retry"
    assert reopen_action({"mic", "call"}, 30.0) == "give_up"
    assert reopen_action({"mic"}, 31.0) == "give_up"
    assert reopen_action({"call"}, 30.0) == "mic_only"


def test_reopen_reports_only_tracks_whose_device_changed():
    old = {"mic": "OBSBOT", "call": "Speakers [Loopback]"}
    assert reported_changes(old, {"mic": "OBSBOT", "call": "Headphones [Loopback]"}) == ["call"]
    assert reported_changes(old, dict(old)) == []
    assert reported_changes(old, {"mic": "OBSBOT"}) == []          # call failed to reopen: nothing opened


def test_a_manual_pick_is_reported_even_when_it_opens_the_same_device():
    old = {"mic": "OBSBOT", "call": "Speakers [Loopback]"}    # the Windows laptop C4: picking the default's own device
    assert reported_changes(old, dict(old), picked="call") == ["call"]
    assert reported_changes(old, {"mic": "Array", "call": "Speakers [Loopback]"}, picked="call") == ["mic", "call"]
