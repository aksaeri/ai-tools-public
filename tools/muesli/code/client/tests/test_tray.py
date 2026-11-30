import logging

import pytest

from muesli_win import tray as tray_mod
from muesli_win.tray import Tray, menu_calls, menu_changed

SNAP = {"state": "recording", "widget_visible": True, "calls": (None, None, False), "hotkey_error": None,
        "header": "Recording", "icon": "rec", "tooltip": "Recording 0:05"}


def test_menu_not_rebuilt_when_only_the_timer_moves():
    assert menu_changed(SNAP, dict(SNAP, tooltip="Recording 0:06")) is False


@pytest.mark.parametrize("key,value", [("state", "paused"), ("widget_visible", False),
                                       ("calls", ("S", "Weekly sync", False)), ("hotkey_error", "Ctrl+Alt+R is used"),
                                       ("header", "No sound from the call for 2 min")])
def test_menu_rebuilt_when_something_it_shows_changes(key, value):
    assert menu_changed(SNAP, dict(SNAP, **{key: value})) is True


def test_menu_built_the_first_time():
    assert menu_changed(None, SNAP) is True


class FakeIcon:
    def __init__(self):
        self.icon = self.title = None
        self.menu_updates = 0

    def update_menu(self):
        self.menu_updates += 1


class FakeApp:
    logger = logging.getLogger("t")

    def __init__(self):
        self.state, self.widget_visible, self.hotkey_error, self.secs = "recording", True, None, 0

    def tray_icon_state(self):
        return "rec"

    def tray_status(self):
        return f"Recording 0:{self.secs:02d}"

    def menu_status(self):
        return "Recording"


class FakeUploader:
    def __init__(self):
        self.status = None

    def sessions(self):
        return [{"id": "S", "status": self.status, "title": "T", "review_url": "u"}]


@pytest.fixture
def tray(monkeypatch, tmp_path):
    monkeypatch.setattr(tray_mod.winglue, "small_icon_px", lambda: 24)
    app, up = FakeApp(), FakeUploader()
    t = Tray(app, None, up, tmp_path / "muesli.log", None)
    t.icon = FakeIcon()
    return t, app, up


def test_ticking_timer_updates_tooltip_but_not_menu(tray):
    t, app, up = tray
    for s in range(10):
        app.secs = s
        t.update()
    assert t.icon.menu_updates == 1 and t.icon.title == "muesli: Recording 0:09"


def test_refresh_menu_rereads_last_session_and_rebuilds(tray):
    t, app, up = tray
    t.update()
    up.status = "review_open"           # within the 5 s cache: a plain update wouldn't see it
    t.refresh_menu()
    assert t.icon.menu_updates == 2 and t._calls()["review"]["id"] == "S"


def call(sid, status, title=None):
    return {"id": sid, "status": status, "title": title, "review_url": f"http://r/{sid}" if title else None}


def test_older_call_ready_to_review_stays_in_the_menu_after_a_newer_one_fails():
    c = menu_calls([call("A", "review_open", "Weekly sync"), call("B", "failed")])   # the Windows laptop U1 + U3
    assert c["review"]["id"] == "A" and c["review"]["title"] == "Weekly sync"
    assert c["failed"] is True


def test_newest_reviewable_call_is_the_one_offered():
    c = menu_calls([call("A", "review_open", "Old"), call("B", "filing"), call("C", "review_open", "New")])
    assert c["review"]["id"] == "C" and c["failed"] is False


def test_failure_line_only_when_the_newest_call_failed():
    assert menu_calls([call("A", "failed")]) == {"review": None, "failed": True}
    assert menu_calls([call("A", "failed"), call("B", "queued")]) == {"review": None, "failed": False}
    assert menu_calls([]) == {"review": None, "failed": False}


def _menu_for(monkeypatch, tmp_path, state, widget_visible):
    monkeypatch.setenv("PYSTRAY_BACKEND", "dummy")
    monkeypatch.setattr(tray_mod.os, "startfile", lambda p: None, raising=False)
    monkeypatch.setattr(tray_mod.winglue, "small_icon_px", lambda: 24)
    calls = []
    app = FakeApp()
    app.state, app.widget_visible = state, widget_visible
    for name in ("start", "toggle_pause", "stop", "show_widget", "discard_from_tray", "reset_widget_pos", "quit"):
        setattr(app, name, lambda *a, n=name: calls.append(n))
    ui = type("Ui", (), {"post": staticmethod(lambda fn, *a: fn(*a))})()
    t = Tray(app, ui, FakeUploader(), tmp_path / "muesli.log", lambda: None)
    return t._menu(), calls


def test_left_click_shows_the_window_and_never_starts_a_recording(monkeypatch, tmp_path):
    # pystray runs the default item on a left click; it used to be Record (accidental recordings)
    menu, calls = _menu_for(monkeypatch, tmp_path, "idle", False)
    menu(None)
    assert calls == ["show_widget"]


def test_menu_offers_discard_while_recording_and_reset_position_always(monkeypatch, tmp_path):
    menu, _ = _menu_for(monkeypatch, tmp_path, "recording", True)
    texts = [i.text for i in menu.items if i.visible]
    assert "Discard recording…" in texts and "Reset window position" in texts
    assert "Show window" not in texts
    menu, _ = _menu_for(monkeypatch, tmp_path, "idle", False)
    texts = [i.text for i in menu.items if i.visible]
    assert "Discard recording…" not in texts and "Show window" in texts and "Record" in texts
