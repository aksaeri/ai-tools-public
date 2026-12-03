import logging

from voice_key_win.tray import Tray, make_icon


class FakeQueue:
    def __init__(self, n=0):
        self._n = n

    def count(self):
        return self._n

    def all_retryable(self):
        return list(range(self._n))


class FakeApp:
    def __init__(self):
        self.state = "idle"
        self.healthy = True
        self.hotkey_error = None
        self.cfg = {"device_name": None, "notifications": True, "sounds": True}
        self.queue = FakeQueue(0)
        self.logger = logging.getLogger("test")

    @property
    def queued(self):
        return self.queue.count()


class FakeIcon:
    def __init__(self):
        self.icon = None
        self.title = None
        self.menu = None
        self.notified = []

    def notify(self, body, title):
        self.notified.append((title, body))


def test_make_icon_sizes_and_mode():
    for state in ("idle", "recording", "transcribing", "unhealthy"):
        img = make_icon(state, False)
        assert img.size == (64, 64)
        assert img.mode == "RGBA"

def test_status_ok():
    app = FakeApp()
    tray = Tray(app, "cfg.json", "log.txt")
    assert tray._status() == "Ready"

def test_status_unhealthy():
    app = FakeApp()
    app.healthy = False
    tray = Tray(app, "cfg.json", "log.txt")
    assert "unreachable" in tray._status()

def test_status_hotkey_error():
    app = FakeApp()
    app.hotkey_error = "hotkey ctrl+shift+; is taken by another app"
    tray = Tray(app, "cfg.json", "log.txt")
    assert tray._status() == f"Shortcut problem: {app.hotkey_error}"

def test_update_repaints_and_skips_and_rebuilds_menu_only_on_menu_change():
    app = FakeApp()
    tray = Tray(app, "cfg.json", "log.txt")
    tray.icon = FakeIcon()
    menu_calls = []
    tray._menu = lambda: menu_calls.append(1) or "MENU"

    tray.update()  # first call: nothing cached yet, always rebuilds both
    assert len(menu_calls) == 1
    icon_after_first = tray.icon.icon
    title_after_first = tray.icon.title

    tray.update()  # nothing changed: no repaint, no menu rebuild
    assert tray.icon.icon is icon_after_first
    assert tray.icon.title == title_after_first
    assert len(menu_calls) == 1

    app.state = "recording"
    tray.update()  # state changed: icon repaints, but menu excludes state
    assert tray.icon.icon is not icon_after_first
    assert len(menu_calls) == 1

    app.queue = FakeQueue(1)
    tray.update()  # queued count changed: present in both snapshots
    assert len(menu_calls) == 2

def test_notify_respects_notifications_flag():
    app = FakeApp()
    app.cfg["notifications"] = False
    tray = Tray(app, "cfg.json", "log.txt")
    tray.icon = FakeIcon()
    tray.notify("Title", "Body")
    assert tray.icon.notified == []

def test_notify_sends_when_enabled():
    app = FakeApp()
    tray = Tray(app, "cfg.json", "log.txt")
    tray.icon = FakeIcon()
    tray.notify("Title", "Body")
    assert tray.icon.notified == [("Title", "Body")]


def test_make_icon_draws_at_any_size():
    big = make_icon("recording", False, 256)
    assert big.size == (256, 256)
    # the mic body is filled at the centre of its 64-grid box, scaled
    assert big.getpixel((128, 80))[:3] == (0xd3, 0x3a, 0x2c)


def test_make_icon_default_size_unchanged():
    assert make_icon("idle", True).tobytes() == make_icon("idle", True, 64).tobytes()


def test_write_app_icon_is_a_multi_size_ico(tmp_path):
    from PIL import Image
    from voice_key_win.tray import write_app_icon

    path = tmp_path / "sub" / "voice-key.ico"
    write_app_icon(path)
    write_app_icon(path)  # overwriting an existing icon is fine
    with Image.open(path) as ico:
        assert ico.format == "ICO"
        assert {(16, 16), (32, 32), (256, 256)} <= set(ico.info["sizes"])
    assert not path.with_suffix(".ico.tmp").exists()



def test_status_line_and_shortcut_are_written_the_shared_way():
    from voice_key_win.tray import pretty_hotkey, status_line
    assert status_line(False, 2, None) == "Server unreachable · 2 queued"
    assert pretty_hotkey("ctrl+shift+;") == "Ctrl+Shift+;"
    assert pretty_hotkey("ctrl+alt+r") == "Ctrl+Alt+R"


def test_tray_icon_follows_the_taskbar_and_is_red_while_recording():
    from voice_key_win.icons import TRAY_RED, tray_icon

    def inks(img):
        return {p[:3] for p in img.getdata() if p[3] > 250}
    assert inks(tray_icon("idle", light_taskbar=False)) == {(255, 255, 255)}
    assert inks(tray_icon("idle", light_taskbar=True)) == {(59, 59, 59)}
    assert inks(tray_icon("recording")) == {TRAY_RED}
    assert tray_icon("idle").size == (64, 64)


def test_app_icon_ico_is_the_wave(tmp_path):
    from voice_key_win.tray import write_app_icon
    write_app_icon(tmp_path / "vk.ico")
    assert (tmp_path / "vk.ico").stat().st_size > 1000
