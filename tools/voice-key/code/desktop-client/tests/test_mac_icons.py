import io

from PIL import Image

from voice_key_mac import icons


def _img(png):
    return Image.open(io.BytesIO(png)).convert("RGBA")


def test_menu_icons_are_18pt_high_at_2x():
    png, _ = icons.menu_icon("idle")
    assert _img(png).size == (40, 36)
    assert _img(icons.menu_icon("idle", scale=1)[0]).size == (20, 18)


def test_only_recording_is_in_colour_the_rest_follow_the_menu_bar():
    # A template image is black plus alpha; macOS paints it in the menu
    # bar's colour, which is what makes it visible on a dark wallpaper.
    for state in ("idle", "transcribing", "unhealthy"):
        for queued in (False, True):
            png, template = icons.menu_icon(state, queued)
            assert template
            px = [p for p in _img(png).getdata() if p[3]]
            assert px and all(p[:3] == (0, 0, 0) for p in px), state
    png, template = icons.menu_icon("recording")
    assert not template
    assert any(p[0] > 200 and p[1] < 100 and p[3] == 255 for p in _img(png).getdata()), "red"


def test_states_differ_in_shape_not_only_colour():
    alphas = {s: _img(icons.menu_icon(s)[0]).getchannel("A").tobytes() for s in icons.STATES}
    assert len(set(alphas.values())) == len(icons.STATES)
    assert icons.menu_icon("idle", True)[0] != icons.menu_icon("idle")[0], "queued shows a badge"


def test_the_recording_wave_follows_the_mic_level():
    quiet = icons.live_heights(0.0, 0)
    loud = icons.live_heights(1.0, 0)
    assert all(q < l for q, l in zip(quiet, loud))
    assert max(loud) <= icons.H_PT and min(quiet) >= 3.0, "bars stay inside the slot, never vanish"
    assert icons.menu_icon("recording", level=0.2)[0] != icons.menu_icon("recording", level=0.9)[0]
    assert icons.live_heights(0.5, 0) != icons.live_heights(0.5, 1), "a steady voice still moves"


def test_transcribing_animates_through_three_frames():
    frames = {icons.menu_icon("transcribing", frame=f)[0] for f in range(3)}
    assert len(frames) == 3
    assert icons.menu_icon("transcribing", frame=3)[0] == icons.menu_icon("transcribing", frame=0)[0]


def test_unknown_states_draw_as_idle():
    assert icons.menu_icon("mystery") == icons.menu_icon("idle")


def test_app_icon_fills_the_macos_grid():
    img = icons.app_icon(1024)
    assert img.size == (1024, 1024)
    a = img.getchannel("A")
    assert a.getpixel((512, 512)) == 255
    assert a.getpixel((40, 40)) == 0, "the corners are clear, outside the rounded square"
