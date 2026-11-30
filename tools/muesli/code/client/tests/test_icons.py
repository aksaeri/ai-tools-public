import pytest
from PIL import ImageColor

from muesli_win.icons import COLORS, make_icon, tray_state


def coverage(im):
    a = im.getchannel("A")
    return sum(a.getdata()) / (255 * im.width * im.height)


@pytest.mark.parametrize("size", [16, 20, 24, 32])
@pytest.mark.parametrize("state", list(COLORS))
def test_size_and_colour(state, size):
    im = make_icon(state, size)
    assert im.size == (size, size) and im.mode == "RGBA"
    solid = [p for p in im.getdata() if p[3] > 200]
    assert solid, "no solid pixels: illegible at this size"
    want = ImageColor.getrgb(COLORS[state])
    avg = [sum(p[i] for p in solid) / len(solid) for i in range(3)]
    assert all(abs(a - w) < 12 for a, w in zip(avg, want))


@pytest.mark.parametrize("size", [16, 24, 32])
def test_pending_is_hollow(size):
    full, hollow = coverage(make_icon("idle", size)), coverage(make_icon("pending", size))
    assert 0.2 * full < hollow < 0.8 * full


def test_bubbles_are_separated_by_a_gap():
    im = make_icon("rec", 32)
    # the gap runs beside the front bubble's straight right edge (x 10.5-11.6 in
    # 16-unit space) where it overlaps the back bubble; pixel (21, 15) at 32 px
    # covers x 10.5-11.0, y 7.5-8.0
    assert im.getpixel((21, 15))[3] < 80


def test_paused_and_warning_differ_from_recording():
    assert len({COLORS["rec"], COLORS["paused"], COLORS["warn"], COLORS["idle"]}) == 4


@pytest.mark.parametrize("app_state,warning,pending,want", [
    ("idle", False, False, "idle"),
    ("idle", False, True, "pending"),
    ("recording", False, True, "rec"),
    ("recording", True, False, "warn"),
    ("paused", True, False, "paused"),
])
def test_tray_state(app_state, warning, pending, want):
    assert tray_state(app_state, warning, pending) == want


def test_write_ico_has_every_shortcut_size(tmp_path):
    from PIL import Image
    from muesli_win.icons import write_ico
    import time
    t = time.monotonic()
    p = write_ico(tmp_path / "muesli.ico")
    assert time.monotonic() - t < 2.0   # it runs at every startup
    im = Image.open(p)
    assert im.format == "ICO"
    assert {16, 20, 24, 32, 40, 48, 64, 256} <= {w for w, h in im.info["sizes"]}
