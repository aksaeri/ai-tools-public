from muesli_win.layout import (bottom_line, chips, drag_origin, fmt_elapsed, popup_origin, scaled_size,
                               short_name, widget_origin)

WORK = (0, 0, 3840, 2088)   # the Windows laptop 4K, taskbar 72 px at 150%


def test_scaled_size_is_fixed_240_by_116():
    assert scaled_size(1.0) == (240, 116)
    assert scaled_size(1.5) == (360, 174)


def test_default_origin_bottom_right_above_taskbar():
    assert widget_origin(WORK, (360, 174)) == (3840 - 360 - 12, 2088 - 174 - 12)


def test_saved_origin_clamped_onto_screen():
    assert widget_origin(WORK, (360, 174), saved=[5000, -40]) == (3840 - 360, 0)
    assert widget_origin(WORK, (360, 174), saved=[100, 200]) == (100, 200)


def test_popup_opens_to_the_left_bottom_aligned():
    x, y = popup_origin((3468, 1902, 360, 174), (330, 200), WORK)
    assert x == 3468 - 330 - 8 and y == 1902 + 174 - 200


def test_popup_goes_above_when_widget_is_at_the_left_edge():
    x, y = popup_origin((0, 1902, 360, 174), (330, 200), WORK)
    assert y == 1902 - 200 - 8 and x == 360 - 330


def test_fmt_elapsed():
    assert fmt_elapsed(0) == "0:00"
    assert fmt_elapsed(768.9) == "12:48"
    assert fmt_elapsed(3723) == "1:02:03"


def test_names():
    assert short_name("Hugo Lindqvist") == "Hugo L."
    assert short_name("Ana") == "Ana"
    assert chips([]) == ""
    assert chips(["Hugo Lindqvist"]) == "Hugo L."
    assert chips(["Hugo Lindqvist", "Ana Moreira", "Rob"]) == "Hugo L. +2"


def test_bottom_line_priority():
    assert bottom_line("call", 120, True, True) == ("No sound from the call for 2 min", "warn")
    assert bottom_line("mic", 120, False, False) == ("No sound from your mic for 2 min", "warn")
    assert bottom_line(None, 120, True, True) == ("Offline: audio is kept on this laptop", "info")
    assert bottom_line(None, 120, False, True) == ("Bluetooth mic: may sound worse", "info")
    assert bottom_line(None, 120, False, False) == ("", "")


def test_device_menu_opens_left_of_the_window_never_over_it():
    widget, menu = (2920, 1472, 360, 174), (420, 150)      # the Windows laptop C4: the menu hid under the window
    x, y = popup_origin(widget, menu, WORK)
    assert x + menu[0] <= widget[0]
    assert y + menu[1] == widget[1] + widget[3]
    x, y = popup_origin((3468, 1902, 360, 174), (420, 400), WORK)   # taller than the space beside it
    assert x + 420 <= 3468 and y + 400 <= WORK[3]


def test_drag_follows_the_pointer_from_where_the_drag_began():
    # from the pointer's movement since the press, never the window's current spot
    assert drag_origin((2846, 668), (2900, 700), (2950, 690)) == (2896, 658)
    assert drag_origin((2846, 668), (2900, 700), (2900, 700)) == (2846, 668)
