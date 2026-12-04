"""Mac design tokens shared with muesli, the meeting recorder (agreed 4 Dec
2026 in a shared design note: menus, colours, corners, timer).

The recording window keeps the base colours it shares with Windows
(voice_key_win.overlay), but on the Mac the recording dot is system red, and
the level meter is system green ("sound is arriving"), as in muesli. In
private (on-device) mode the background is the shared violet pair.
"""
from __future__ import annotations

from voice_key_win.overlay import DARK, LIGHT

from .private_cues import PRIVATE_BG

SYSTEM_RED = {"light": "#FF3B30", "dark": "#FF453A"}
SYSTEM_GREEN = {"light": "#34C759", "dark": "#30D158"}
CORNER_PT = 10.0
SHORTCUT = "⌃⇧;"          # Ctrl+Shift+; shown the Mac way


def mac_palette(dark: bool, private: bool) -> dict:
    mode = "dark" if dark else "light"
    pal = dict(DARK if dark else LIGHT, rec=SYSTEM_RED[mode], level=SYSTEM_GREEN[mode])
    if private:
        pal["bg"], pal["border"] = PRIVATE_BG[mode]
    return pal


def status_line(on_device: bool, local_state: str | None, healthy: bool, queued: int,
                hotkey_error: str | None) -> str:
    """The menu's first, greyed line: sentence case, no app name."""
    if hotkey_error:
        return f"Shortcut problem: {hotkey_error}"
    if on_device:
        return {"loading": "Private: loading models…", "ready": "Private: ready",
                "failed": "Private: models failed to load", "off": "Private: starting…"}.get(
            local_state or "off", f"Private: {local_state}")
    base = "Ready" if healthy else "Server unreachable"
    return base + (f" · {queued} queued" if queued else "")
