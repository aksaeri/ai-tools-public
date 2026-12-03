"""Tray icon: two speech bubbles, one colour per state (UI decision: no small
overlay glyphs; legible at 16-32 px on a dark taskbar)."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PIL import Image, ImageChops, ImageDraw

COLORS = {"idle": "#d6d6d6", "rec": "#ff5a4c", "paused": "#5aa2ff", "warn": "#ffb224", "pending": "#d6d6d6"}
_SS = 4
_cache: dict[tuple[str, int], Image.Image] = {}


def _mask(n: int, back: bool) -> Image.Image:
    k = n / 16
    m = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(m)
    if back:
        d.rounded_rectangle([6 * k, 1 * k, 15 * k, 9 * k], radius=2.5 * k, fill=255)
        d.polygon([(10 * k, 8.5 * k), (12.5 * k, 8.5 * k), (12.5 * k, 11.5 * k)], fill=255)
    else:
        d.rounded_rectangle([1 * k, 5 * k, 10.5 * k, 13 * k], radius=2.5 * k, fill=255)
        d.polygon([(3 * k, 12.5 * k), (5.5 * k, 12.5 * k), (3 * k, 15.5 * k)], fill=255)
    return m


def _square(m: Image.Image, px: int, op) -> Image.Image:
    """Square max/min filter, done as two 1-D passes (same result as PIL's Max/MinFilter,
    which compares every pixel against the whole (2px+1)^2 square and gets very slow)."""
    a = np.asarray(m)
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (px, px)
        win = sliding_window_view(np.pad(a, pad, mode="edge"), 2 * px + 1, axis=axis)
        a = op(win, axis=-1)
    return Image.fromarray(np.ascontiguousarray(a, dtype=np.uint8), "L")


def _grow(m: Image.Image, px: int) -> Image.Image:
    return _square(m, px, np.max)


def _shrink(m: Image.Image, px: int) -> Image.Image:
    return _square(m, px, np.min)


def make_icon(state: str, size: int = 24, color: str | None = None) -> Image.Image:
    """color overrides the state's colour (the Mac's recording red is the system red)."""
    key = (state, size, color)
    if key not in _cache:
        n = min(size, 64) * _SS   # the min/max filters get very slow above this; larger icons upscale the mask
        k = n / 16
        back, front = _mask(n, True), _mask(n, False)
        gap = _grow(front, max(1, round(1.1 * k)))
        if state == "pending":
            w = max(1, round(1.4 * k))
            back_o = ImageChops.subtract(back, _shrink(back, w))
            front_o = ImageChops.subtract(front, _shrink(front, w))
            alpha = ImageChops.lighter(ImageChops.subtract(back_o, gap), front_o)
        else:
            alpha = ImageChops.lighter(ImageChops.subtract(back, gap), front)
        # downscale only the mask: resizing RGBA rings the colour of thin outlines
        img = Image.new("RGBA", (size, size), color or COLORS.get(state, COLORS["idle"]))
        img.putalpha(alpha.resize((size, size), Image.LANCZOS))
        _cache[key] = img
    return _cache[key].copy()


def tray_state(app_state: str, warning: bool, pending: bool) -> str:
    if app_state == "recording":
        return "warn" if warning else "rec"
    if app_state == "paused":
        return "paused"
    return "pending" if pending else "idle"


ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


def write_ico(path, state: str = "rec"):
    """A multi-size .ico for the desktop shortcut (Windows picks the size per DPI)."""
    make_icon(state, 256).save(path, format="ICO", sizes=[(s, s) for s in ICO_SIZES])
    return path
