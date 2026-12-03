"""Voice Key's artwork, drawn with Pillow so it builds and tests anywhere:
the Mac menu bar, the Mac app icon and (since 4 Dec 2026) the Windows tray.

One idea throughout: a sound wave, your voice.

Menu bar (menu_icon): a bold five-bar wave, full height (18 pt), in the
style of Apple's own menu bar symbols. Everything except recording is a
*template* image: black with alpha only, which macOS paints in the menu
bar's own colour, so it sits beside Wi-Fi and the clock in light and dark
mode and on any wallpaper. States differ in shape, not only colour:

    idle          the wave, still
    recording     the wave in red, its bars moving with the mic level
    transcribing  three dots, pulsing in turn (frames 0-2)
    unhealthy     the wave struck through, as macOS's "mic.slash"
    queued        a dot at the top right

App icon (app_icon): the same wave in white on a red rounded square, in
the macOS 11+ icon shape and grid (824 of 1024 px).
"""
from __future__ import annotations

import functools
import io

from PIL import Image, ImageDraw, ImageFilter

W_PT, H_PT = 20, 18        # menu bar glyph, points
SS = 8                     # supersampling factor, then downscaled: smooth edges
RED = (255, 59, 48)        # the system red (NSColor.systemRed, light mode)
STATES = ("idle", "recording", "transcribing", "unhealthy")
WAVE = (5.0, 10.0, 16.0, 10.0, 5.0)        # still wave, bar heights in points
SHAPE = (0.45, 0.8, 1.0, 0.8, 0.5)         # live wave: each bar's share of the level
WOBBLE = ((0.85, 1.0, 0.9, 1.0, 0.8), (1.0, 0.85, 1.0, 0.9, 1.0),
          (0.9, 1.0, 0.85, 1.0, 0.9), (1.0, 0.9, 1.0, 0.85, 0.95))
BAR_W, GAP = 2.2, 1.6
BLACK = (0, 0, 0, 255)


def is_template(state: str) -> bool:
    return state != "recording"


def live_heights(level: float, frame: int) -> tuple[float, ...]:
    """Bar heights for a mic level in 0..1; [frame] varies the bars a little
    so even a steady voice looks alive."""
    level = min(1.0, max(0.0, level))
    wob = WOBBLE[frame % len(WOBBLE)]
    return tuple(max(3.0, H_PT * 0.9 * sh * w * (0.25 + 0.75 * level)) for sh, w in zip(SHAPE, wob))


def _canvas(scale: int):
    k = scale * SS
    img = Image.new("RGBA", (W_PT * k, H_PT * k), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img), k


def _bars(d, k, heights, ink):
    n = len(heights)
    x0 = W_PT / 2 - (n * BAR_W + (n - 1) * GAP) / 2
    for i, h in enumerate(heights):
        x = x0 + i * (BAR_W + GAP)
        d.rounded_rectangle([x * k, (H_PT / 2 - h / 2) * k, (x + BAR_W) * k, (H_PT / 2 + h / 2) * k],
                            radius=BAR_W / 2 * k, fill=ink)


def _cut(img, mask_draw_fn):
    """Clear the pixels under a shape (alpha to 0): a knockout."""
    mask = Image.new("L", img.size, 0)
    mask_draw_fn(ImageDraw.Draw(mask))
    img.putalpha(Image.composite(Image.new("L", img.size, 0), img.getchannel("A"), mask))


def _menu_rgba(state: str, queued: bool, frame: int, level: float, scale: int) -> Image.Image:
    img, d, k = _canvas(scale)
    if state == "recording":
        _bars(d, k, live_heights(level, frame), RED + (255,))
    elif state == "transcribing":
        r, step = 2.0, 5.4
        for i in range(3):
            x = W_PT / 2 + (i - 1) * step
            a = 255 if i == frame % 3 else 90
            d.ellipse([(x - r) * k, (H_PT / 2 - r) * k, (x + r) * k, (H_PT / 2 + r) * k], fill=(0, 0, 0, a))
    else:
        _bars(d, k, WAVE, BLACK)
    if state == "unhealthy":
        # a slash with a clear gap either side, like mic.slash
        a, b = (3.0 * k, 1.6 * k), ((W_PT - 3.0) * k, (H_PT - 1.6) * k)
        _cut(img, lambda m: m.line([a, b], fill=255, width=round(4.2 * k)))
        ImageDraw.Draw(img).line([a, b], fill=BLACK, width=round(1.6 * k))
    if queued:
        bx, by, br = W_PT - 2.4, 2.4, 2.3
        g = br + 1.1
        _cut(img, lambda m: m.ellipse([(bx - g) * k, (by - g) * k, (bx + g) * k, (by + g) * k], fill=255))
        ink = RED + (255,) if state == "recording" else BLACK
        ImageDraw.Draw(img).ellipse([(bx - br) * k, (by - br) * k, (bx + br) * k, (by + br) * k], fill=ink)
    return img.resize((W_PT * scale, H_PT * scale), Image.LANCZOS)


@functools.lru_cache(maxsize=256)
def menu_icon(state: str, queued: bool = False, frame: int = 0, level: float = 0.0,
              scale: int = 2) -> tuple[bytes, bool]:
    """PNG bytes at [scale]x (shown at 20 x 18 pt) and whether it is a
    template. [level] (0..1) drives the recording wave; quantise it, since
    each distinct value is drawn once and cached."""
    state = state if state in STATES else "idle"
    buf = io.BytesIO()
    _menu_rgba(state, queued, frame, level, scale).save(buf, format="PNG")
    return buf.getvalue(), is_template(state)


def _vgradient(size, top, bottom):
    g = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        g.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return g.resize(size, Image.BICUBIC)


def app_icon(size: int = 1024) -> Image.Image:
    """The bundle icon: 1024 px master, macOS 11+ grid (an 824 px body)."""
    S = 1024 * 2                                      # draw at 2x, then downscale
    u = S / 1024
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    body = [100 * u, 100 * u, 924 * u, 924 * u]
    radius = 185 * u
    # soft drop shadow under the body, as Apple's template has
    sh = Image.new("L", (S, S), 0)
    ImageDraw.Draw(sh).rounded_rectangle([body[0], body[1] + 12 * u, body[2], body[3] + 12 * u],
                                         radius=radius, fill=110)
    sh = sh.filter(ImageFilter.GaussianBlur(14 * u))
    img.paste(Image.new("RGBA", (S, S), (0, 0, 0, 255)), (0, 0), sh)

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(body, radius=radius, fill=255)
    img.paste(_vgradient((S, S), (255, 112, 92), (214, 32, 52)), (0, 0), mask)

    # the wave, white, with a faint shadow so it lifts off the red
    heights = [h / WAVE[2] * 470 for h in WAVE]       # the tallest bar: 470 of 824
    bw, gap = 74 * u, 46 * u
    x0 = S / 2 - (len(heights) * bw + (len(heights) - 1) * gap) / 2
    for layer, (dy, ink) in enumerate(((10 * u, (120, 0, 20, 90)), (0, (255, 255, 255, 255)))):
        lay = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        for i, h in enumerate(heights):
            x = x0 + i * (bw + gap)
            d.rounded_rectangle([x, S / 2 - h * u / 2 + dy, x + bw, S / 2 + h * u / 2 + dy],
                                radius=bw / 2, fill=ink)
        if layer == 0:
            lay = lay.filter(ImageFilter.GaussianBlur(10 * u))
        img.alpha_composite(lay)
    return img.resize((size, size), Image.LANCZOS)


ICNS_SIZES = [(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)]


def write_icns(path) -> bool:
    """Write the app icon as .icns; False if this Pillow can't."""
    try:
        app_icon(1024).save(path, format="ICNS", sizes=ICNS_SIZES)
        return True
    except Exception:
        return False



# -- Windows tray (4 Dec 2026, shared with muesli-win) -----------------------
TRAY_IDLE_LIGHT_TASKBAR = (59, 59, 59)   # #3B3B3B, as muesli-win
TRAY_RED = (255, 90, 76)       # #FF5A4C: both apps' tray red; Fluent's #C42B1C goes muddy at 16 px


def tray_icon(state: str, queued: bool = False, frame: int = 0, level: float = 0.0,
              light_taskbar: bool = False, size: int = 64):
    """The menu-bar glyph for the Windows tray: monochrome to suit the taskbar
    (white on a dark taskbar, dark grey on a light one), red while recording."""
    state = state if state in STATES else "idle"
    g = _menu_rgba(state, queued, frame, level, 3)
    ink = TRAY_RED if state == "recording" else (TRAY_IDLE_LIGHT_TASKBAR if light_taskbar else (255, 255, 255))
    scale = min(size / g.width, size / g.height)
    alpha = g.getchannel("A").resize((round(g.width * scale), round(g.height * scale)), Image.LANCZOS)
    tinted = Image.new("RGBA", alpha.size, ink + (255,))     # one solid ink, shaped by the alpha
    tinted.putalpha(alpha)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(tinted, ((size - tinted.width) // 2, (size - tinted.height) // 2))   # a copy: no blending with the empty canvas
    return out


__all__ = ["W_PT", "H_PT", "SS", "RED", "STATES", "WAVE", "is_template", "live_heights", "menu_icon",
           "app_icon", "write_icns", "ICNS_SIZES", "tray_icon", "TRAY_RED"]
