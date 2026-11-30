import pytest

from muesli_win.controls import KeyOnce, StopConfirm, format_hotkey, move_selection, parse_hotkey, spec_from_tk


def test_single_press_never_stops():
    sc = StopConfirm(3.0)
    assert sc.press(10.0) == "arm"
    assert sc.armed(12.9)
    assert not sc.armed(13.1)
    assert sc.press(20.0) == "arm"          # an old arm never turns a later press into a stop


def test_second_press_within_window_stops():
    sc = StopConfirm(3.0)
    sc.press(10.0)
    assert sc.press(12.5) == "stop"
    assert not sc.armed(12.6)               # resets after stopping


def test_reset_disarms():
    sc = StopConfirm(3.0)
    sc.press(1.0)
    sc.reset()
    assert sc.press(1.5) == "arm"


def test_parse_hotkey():
    mods, vk = parse_hotkey("ctrl+alt+r")
    assert mods == 0x4000 | 0x2 | 0x1 and vk == ord("R")
    assert parse_hotkey("ctrl+shift+f13")[1] == 0x7C
    with pytest.raises(ValueError):
        parse_hotkey("ctrl+alt")
    with pytest.raises(ValueError):
        parse_hotkey("hyper+r")


def test_format_hotkey():
    assert format_hotkey("ctrl+alt+r") == "Ctrl+Alt+R"
    assert format_hotkey("ctrl+shift+f9") == "Ctrl+Shift+F9"


@pytest.mark.parametrize("state,keysym,want", [
    (0x4 | 0x20000, "r", "ctrl+alt+r"),       # tk on Windows: Control=0x4, Alt=0x20000
    (0x4 | 0x1, "M", "ctrl+shift+m"),         # Shift=0x1
    (0x4, "F9", "ctrl+f9"),
    (0x4, "Control_L", None),                 # bare modifier
    (0x0, "r", None),                         # no Ctrl/Alt/Win: would steal typing
    (0x1, "r", None),                         # Shift alone is not enough
    (0x4 | 0x20000, "semicolon", "ctrl+alt+;"),
])
def test_spec_from_tk(state, keysym, want):
    assert spec_from_tk(state, keysym) == want
    if want:
        parse_hotkey(want)


def test_arrow_moves_selection_one_row_and_wraps():
    assert move_selection(0, 1, 5) == 1
    assert move_selection(1, 1, 5) == 2
    assert move_selection(4, 1, 5) == 0
    assert move_selection(0, -1, 5) == 4
    assert move_selection(3, 1, 0) == 0


def test_one_key_press_delivered_twice_counts_once():
    k = KeyOnce()
    assert k.fresh("Down", 1000)
    assert not k.fresh("Down", 1000)        # the same press again (the Windows laptop W4: two rows per press)
    k.released("Down")
    assert k.fresh("Down", 1300)            # a second press
    assert k.fresh("Up", 1331)


def test_duplicate_in_the_next_clock_tick_still_counts_once():
    # the Windows laptop W4 re-test: one Down moved two rows, then Up, Up moved three. The second delivery
    # of a press can carry the next ~16 ms Windows clock tick, so a same-time check caught only one.
    k = KeyOnce()
    assert k.fresh("Down", 1000)
    assert not k.fresh("Down", 1016)
    k.released("Down")
    assert k.fresh("Up", 2000)
    assert not k.fresh("Up", 2015)
    k.released("Up")
    assert k.fresh("Up", 3000)
    assert not k.fresh("Up", 3000)
    k.released("Up")


def test_holding_a_key_repeats_one_row_at_a_time():
    k = KeyOnce()
    assert k.fresh("Down", 5000)
    assert not k.fresh("Down", 5100)        # held, before the repeat delay: a duplicate
    assert k.fresh("Down", 5500)            # Windows auto-repeat: presses with no release between
    assert not k.fresh("Down", 5510)        # that repeat delivered twice
    assert k.fresh("Down", 5533)
    assert k.fresh("Down", 5566)


def test_a_lost_release_does_not_swallow_the_next_press():
    k = KeyOnce()
    assert k.fresh("Down", 7000)
    assert k.fresh("Down", 9000)
    assert k.fresh("Down", 50)              # the 32-bit event clock wrapped
