import os
import threading
import time
from pathlib import Path

from PIL import Image, ImageDraw

COLORS = {"idle": "#888888", "recording": "#d33a2c", "transcribing": "#e6a817"}


def make_icon(state: str, queued: bool, size: int = 64) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = COLORS.get(state, COLORS["idle"])
    k = size / 64  # artwork is laid out on a 64 px grid

    def box(*xy):
        return [round(v * k) for v in xy]

    def w(px):
        return max(1, round(px * k))

    # mic body + stand, simple and legible at 16px
    d.rounded_rectangle(box(22, 8, 42, 38), radius=w(10), fill=color)
    d.arc(box(14, 22, 50, 50), start=0, end=180, fill=color, width=w(5))
    d.line(box(32, 50, 32, 58), fill=color, width=w(5))
    d.line(box(22, 58, 42, 58), fill=color, width=w(5))
    if state == "unhealthy":
        d.line(box(10, 54, 54, 10), fill="#ffffff", width=w(7))
        d.line(box(10, 54, 54, 10), fill="#d33a2c", width=w(3))
    if queued:
        d.ellipse(box(44, 44, 60, 60), fill="#d33a2c")
    return img


ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def write_app_icon(path) -> None:
    """The red mic as a multi-size .ico, for the desktop shortcut.

    Drawn at 256 px rather than scaled up from the 64 px tray icon, so the
    large sizes stay sharp. Written through a temp file because Explorer may
    be reading the old one.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".ico.tmp")
    make_icon("recording", False, 256).save(tmp, format="ICO", sizes=ICO_SIZES)
    os.replace(tmp, path)


class Tray:
    def __init__(self, app, config_path, log_path, on_quit=None):
        self.app = app
        self.on_quit = on_quit
        self.config_path = config_path
        self.log_path = log_path
        self.icon = None
        self._update_lock = threading.Lock()
        self._last_repaint = None
        self._last_menu_snapshot = None

    # -- menu callbacks ------------------------------------------------
    def _status(self):
        if self.app.hotkey_error:
            return f"HOTKEY ERROR: {self.app.hotkey_error}"
        h = "ok" if self.app.healthy else "unreachable"
        return f"server: {h} · {self.app.queued} queued"

    def _pick_mic(self, name):
        def cb(icon, item):
            self.app.cfg["device_name"] = name
            self._save()
        return cb

    def _toggle(self, key):
        def cb(icon, item):
            self.app.cfg[key] = not self.app.cfg[key]
            self._save()
        return cb

    def _save(self):
        from . import config
        config.save(self.config_path, self.app.cfg)
        self.update()

    def _open(self, path):
        try:
            os.startfile(path)
        except Exception as err:
            self.notify("Voice Key", f"Could not open {path}: {err}")

    def _menu(self):
        import pystray
        from .recorder import list_input_devices

        mics = [pystray.MenuItem(
            "System default",
            self._pick_mic(None),
            checked=lambda i: self.app.cfg["device_name"] is None,
            radio=True,
        )]
        for name in list_input_devices():
            mics.append(pystray.MenuItem(
                name, self._pick_mic(name),
                checked=lambda i, n=name: self.app.cfg["device_name"] == n,
                radio=True,
            ))
        items = [
            pystray.MenuItem(self._status(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Microphone", pystray.Menu(*mics)),
        ]
        # menu label must match what clicking it actually drains: both use
        # all_retryable() (pending() would silently skip exhausted clips)
        retryable = len(self.app.queue.all_retryable())
        if retryable:
            label = f"Retry {retryable} queued " + ("clip" if retryable == 1 else "clips")
            items.append(pystray.MenuItem(
                label,
                lambda i, it: self.app.request_drain(include_exhausted=True, from_menu=True),
            ))
        items += [
            pystray.MenuItem("Open log", lambda i, it: self._open(self.log_path)),
            pystray.MenuItem("Open config", lambda i, it: self._open(self.config_path)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sounds", self._toggle("sounds"),
                             checked=lambda i: self.app.cfg["sounds"]),
            pystray.MenuItem("Notifications", self._toggle("notifications"),
                             checked=lambda i: self.app.cfg["notifications"]),
            pystray.MenuItem("Recording window", self._toggle("show_window"),
                             checked=lambda i: self.app.cfg.get("show_window", True)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda i, it: self._quit()),
        ]
        return pystray.Menu(*items)

    def _quit(self):
        self.icon.stop()
        if self.on_quit:
            self.on_quit()

    # -- public --------------------------------------------------------
    def _icon_state(self):
        if self.app.state != "idle":
            return self.app.state
        return "unhealthy" if (not self.app.healthy or self.app.hotkey_error) else "idle"

    def _repaint_snapshot(self):
        # device_name deliberately excluded: it only affects the menu's
        # radio checkmarks, never the icon or title (M6)
        return (
            self.app.state,
            self.app.healthy,
            self.app.queued,
            self.app.hotkey_error,
            len(self.app.queue.all_retryable()),
        )

    def _menu_snapshot(self):
        # excludes state (recording/transcribing churn shouldn't rebuild the
        # menu) and adds a coarse time bucket so a hot-plugged mic surfaces
        # within about a minute even with nothing else changed
        return (
            self.app.healthy,
            self.app.queued,
            self.app.cfg.get("device_name"),
            self.app.hotkey_error,
            len(self.app.queue.all_retryable()),
            int(time.monotonic() // 60),
        )

    def update(self):
        if self.icon is None:
            return
        try:
            with self._update_lock:
                repaint = self._repaint_snapshot()
                if repaint != self._last_repaint:
                    self._last_repaint = repaint
                    self.icon.icon = make_icon(self._icon_state(), self.app.queued > 0)
                    self.icon.title = self._status()
                menu_snap = self._menu_snapshot()
                if menu_snap != self._last_menu_snapshot:
                    self._last_menu_snapshot = menu_snap
                    self.icon.menu = self._menu()
        except Exception as err:
            # a pystray/win32/sounddevice throw during a repaint must not
            # escape into on_hotkey or the poller
            self.app.logger.error("tray update failed: %s", err)

    def notify(self, title, body):
        try:
            if self.icon is not None and self.app.cfg.get("notifications", True):
                try:
                    # pystray's notify() never sets dwInfoFlags, so Windows
                    # plays its default toast sound on top of our WAV cues.
                    # NIIF_NOSOUND (0x10) suppresses it. _message is the same
                    # call pystray's own _notify makes, just with the field
                    # populated — a thin reach into an unversioned surface,
                    # hence the fallback to the public API.
                    from pystray._util import win32 as _w32

                    self.icon._message(
                        _w32.NIM_MODIFY,
                        _w32.NIF_INFO,
                        szInfo=body,
                        szInfoTitle=title,
                        dwInfoFlags=0x10,  # NIIF_NOSOUND
                    )
                except Exception:
                    self.icon.notify(body, title)
        except Exception as err:
            # notify() is called from inside on_hotkey paths (via
            # app.notify_fn); it must never raise into them
            self.app.logger.error("tray notify failed: %s", err)

    def _degraded_menu(self):
        # status line + Open log + Quit only: enough to see what's wrong
        # and get out, when the real menu can't be built
        import pystray

        return pystray.Menu(
            pystray.MenuItem(self._status(), None, enabled=False),
            pystray.MenuItem("Open log", lambda i, it: self._open(self.log_path)),
            pystray.MenuItem("Quit", lambda i, it: self._quit()),
        )

    def start(self):
        """run() on a daemon thread, so Tk (the recording window) can have
        the main thread."""
        threading.Thread(target=self.run, daemon=True, name="tray").start()

    def run(self):
        import pystray

        try:
            menu = self._menu()
        except Exception as err:
            self.app.logger.error("initial menu build failed: %s", err)
            menu = self._degraded_menu()

        self.icon = pystray.Icon(
            "voice-key-win",
            icon=make_icon("idle", False),
            title=self._status(),
            menu=menu,
        )

        def setup(icon):
            # a custom setup callback is responsible for making the icon
            # visible (pystray only does this itself with no setup at all)
            icon.visible = True
            if self.app.hotkey_error:
                # flush the toast the listener tried to send before the
                # icon existed to receive it
                self.notify("Voice Key", self.app.hotkey_error)

        self.icon.run(setup=setup)
