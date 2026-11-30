"""Pure layout for the recording window. The window is one fixed size in
every state (UI decision); everything that could make it grow goes in the
reserved bottom line or in a popup outside it."""
BASE_W, BASE_H = 240, 116


def scaled_size(scale: float) -> tuple[int, int]:
    return round(BASE_W * scale), round(BASE_H * scale)


def _clamp(x, y, w, h, work):
    l, t, r, b = work
    return min(max(x, l), r - w), min(max(y, t), b - h)


def widget_origin(work, size, saved=None, margin: int = 12) -> tuple[int, int]:
    w, h = size
    if saved:
        x, y = saved
    else:
        x, y = work[2] - w - margin, work[3] - h - margin
    return _clamp(x, y, w, h, work)


def drag_origin(win_start, ptr_start, ptr) -> tuple[int, int]:
    """Where the window goes while dragging: its spot at the press, moved by how
    far the pointer has moved since. Worked out from the pointer read at handling
    time, never from the event's coordinates, which Tk on Windows can report
    relative to where the window was when the event was queued (the window crept
    up and right on the Windows laptop)."""
    return win_start[0] + ptr[0] - ptr_start[0], win_start[1] + ptr[1] - ptr_start[1]


def popup_origin(widget, popup, work, gap: int = 8) -> tuple[int, int]:
    wx, wy, ww, wh = widget
    pw, ph = popup
    x, y = wx - pw - gap, wy + wh - ph
    if x < work[0]:
        x, y = wx + ww - pw, wy - ph - gap
    return _clamp(x, y, pw, ph, work)


def fmt_elapsed(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def short_name(name: str) -> str:
    parts = name.split()
    if not parts:
        return ""
    return f"{parts[0]} {parts[-1][0]}." if len(parts) > 1 else parts[0]


def chips(names: list[str]) -> str:
    if not names:
        return ""
    return short_name(names[0]) + (f" +{len(names) - 1}" if len(names) > 1 else "")


def bottom_line(warning, warn_after_s: float, offline: bool, bluetooth: bool) -> tuple[str, str]:
    mins = max(1, round(warn_after_s / 60))
    if warning == "call":
        return f"No sound from the call for {mins} min", "warn"
    if warning == "mic":
        return f"No sound from your mic for {mins} min", "warn"
    if offline:
        return "Offline: audio is kept on this laptop", "info"
    if bluetooth:
        return "Bluetooth mic: may sound worse", "info"
    return "", ""
