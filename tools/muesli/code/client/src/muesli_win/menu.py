"""The tray / menu bar menu, as agreed with Voice Key (docs/design/2026-12-04-shared-mac-design.md):
one item list for both platforms. The Mac sends it to muesli.app; Windows builds pystray items from it."""

PRIVATE_LABEL = "Private next recording (on this Mac)"


def menu_items(app, calls: dict, mics: list[str] | None = None, fmt=None) -> list[dict]:
    """Visible items, in the order agreed with Voice Key (docs/design/2026-12-04-shared-mac-design.md):
    status, main actions, Private, Microphone, Settings, Quit. Each is {id, label, enabled[, checked]
    [, submenu]} or {sep: True}. mics: input device names from muesli.app."""
    from .controls import format_hotkey
    fmt = fmt or format_hotkey          # Windows: Ctrl+Alt+R; the Mac passes its ⌃⌥R formatter
    idle = app.state == "idle"
    rec_key, pause_key = fmt(app.cfg["hotkey_record"]), fmt(app.cfg["hotkey_pause"])
    out = [{"id": "status", "label": app.menu_status(), "enabled": False}, {"sep": True}]
    if idle:
        out.append({"id": "record", "label": f"Record {rec_key}", "enabled": True})
    else:
        out += [{"id": "pause", "label": f"{'Resume' if app.state == 'paused' else 'Pause'} {pause_key}",
                 "enabled": True},
                {"id": "stop", "label": "Stop and save", "enabled": True},
                {"id": "discard", "label": "Discard recording…", "enabled": True}]
    if not app.widget_visible:
        out.append({"id": "show", "label": "Show window", "enabled": True})
    if calls["review"] is not None:
        out += [{"id": "review", "label": f"Review: {calls['review'].get('title') or 'untitled call'}", "enabled": True},
                {"id": "file", "label": "File as is", "enabled": True}]
    if calls["failed"]:
        out.append({"id": "failed", "label": "Last call: transcription failed", "enabled": False})
    if idle and getattr(app, "local_available", False) and not getattr(app, "local_only", False):
        out.append({"id": "local_next", "label": PRIVATE_LABEL, "enabled": True, "checked": bool(app.local_next)})
    current = app.cfg.get("mic_name")
    sub = [{"id": "mic:", "label": "System default", "enabled": True, "checked": current is None}]
    sub += [{"id": f"mic:{n}", "label": n, "enabled": True, "checked": n == current} for n in (mics or [])]
    out += [{"id": "mic", "label": "Microphone", "enabled": True, "submenu": sub},
            {"sep": True},
            {"id": "settings", "label": "Settings…", "enabled": True},
            {"sep": True},
            {"id": "quit", "label": "Quit muesli", "enabled": True}]
    return out
