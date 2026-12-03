"""The tray icon and menu (pystray, detached so tkinter keeps the main thread).
Menu callbacks run on pystray's thread and hand everything to the UI queue."""
import os
import time
from pathlib import Path

from .icons import make_icon
from . import winglue

MENU_KEYS = ("state", "widget_visible", "calls", "hotkey_error", "header")
MONOCHROME = ("idle", "pending")


def tray_color(state: str, light_taskbar: bool) -> str | None:
    """Idle and pending follow the taskbar (shared design with Voice Key): white on a dark taskbar,
    near-black on a light one. Other states keep their colour (recording #FF5A4C in both apps)."""
    if state in MONOCHROME:
        return "#3B3B3B" if light_taskbar else "#FFFFFF"
    return None


def menu_calls(sessions: list[dict]) -> dict:
    """What the menu offers about past calls (sessions oldest first): Review /
    File as is for the newest call ready to review, and the failure line when
    the newest call failed. A newer failure never hides an older call that is
    still waiting for review."""
    ready = [s for s in sessions if s.get("status") == "review_open"]
    return {"review": ready[-1] if ready else None,
            "failed": bool(sessions) and sessions[-1].get("status") == "failed"}


def menu_changed(before: dict | None, after: dict) -> bool:
    """Rebuild the menu only when something it shows changed; the running
    timer lives in the tooltip, so it never forces a rebuild."""
    return before is None or any(before.get(k) != after.get(k) for k in MENU_KEYS)


class Tray:
    def __init__(self, app, ui, uploader, log_path: Path, open_settings):
        self.app, self.ui, self.uploader = app, ui, uploader
        self.log_path = Path(log_path)
        self.open_settings = open_settings
        self.icon = None
        self.px = winglue.small_icon_px()
        self._shown: dict | None = None
        self._last = None
        self._last_at = float("-inf")
        self._force_menu = False
        self._mic_names: list[str] = []
        self._mics_at = float("-inf")

    def _icon_image(self, state: str):
        return make_icon(state, self.px, tray_color(state, winglue.taskbar_is_light()))

    def _do(self, fn, *args):
        return lambda icon, item: self.ui.post(fn, *args)

    def _calls(self) -> dict:
        if time.monotonic() - self._last_at > 5:
            self._last, self._last_at = menu_calls(self.uploader.sessions()), time.monotonic()
        return self._last

    def _review(self):
        r = self._calls()["review"]
        if r and r.get("review_url"):
            self.app.review(r["review_url"])

    def _file(self):
        r = self._calls()["review"]
        if r:
            self.app.file_as_is(r["id"])

    MIC_CACHE_S = 60.0

    def _mics(self) -> list[str]:
        """Microphone names for the menu. While recording, from the open PortAudio; when idle, a
        fresh list at most once a minute (a PortAudio init per menu rebuild would be wasteful)."""
        a = self.app
        if a.recorder is not None:
            return a.recorder.device_names("mic")
        if time.monotonic() - self._mics_at > self.MIC_CACHE_S:
            try:
                from .capture import list_devices
                self._mic_names = list_devices("mic")
            except Exception as err:
                a.logger.warning("microphone list unavailable: %s", err)
            self._mics_at = time.monotonic()
        return self._mic_names

    def _pystray_items(self, items: list[dict]):
        import pystray
        out = []
        for it in items:
            if it.get("sep"):
                out.append(pystray.Menu.SEPARATOR)
                continue
            iid = it["id"]
            sub = it.get("submenu")
            out.append(pystray.MenuItem(
                it["label"],
                pystray.Menu(*self._pystray_items(sub)) if sub else (self._do(self.clicked, iid) if it.get("enabled", True)
                                                                      else None),
                enabled=it.get("enabled", True),
                checked=(lambda i, c=bool(it["checked"]): c) if "checked" in it else None,
                radio="checked" in it and iid.startswith("mic:")))
        return out

    def _items(self):
        """Built each time the menu is shown or updated: the shared list (menu.py), plus the
        left-click action, which pystray runs even when hidden: showing the window, never Record
        (Record as the default started calls by mistake)."""
        import pystray
        from .menu import menu_items
        items = self._pystray_items(menu_items(self.app, self._calls(), self._mics()))
        items.insert(0, pystray.MenuItem("Show window", self._do(self.app.show_widget), default=True, visible=False))
        return items

    def _menu(self):
        import pystray
        return pystray.Menu(self._items)

    def clicked(self, item: str) -> None:
        """A menu item, on the UI thread (the same ids as the Mac's menu)."""
        a = self.app
        if item == "record":
            a.start()
        elif item == "pause":
            a.toggle_pause()
        elif item == "stop":
            a.stop("user")
        elif item == "discard":
            a.discard_from_tray()
        elif item == "show":
            a.show_widget()
        elif item == "review":
            self._review()
        elif item == "file":
            self._file()
        elif item.startswith("mic:"):
            a.choose_device("mic", item[4:] or None)
            self._force_menu = True
            self.update()
        elif item == "settings":
            self.open_settings()
        elif item == "quit":
            a.quit()

    def start(self) -> None:
        """Run pystray's own loop on a daemon thread; tkinter keeps the main thread."""
        import threading

        import pystray
        self.icon = pystray.Icon("muesli", icon=self._icon_image("idle"), title="muesli", menu=self._menu())

        def setup(icon):
            icon.visible = True       # a custom setup must show the icon itself
        threading.Thread(target=self.icon.run, kwargs={"setup": setup}, daemon=True, name="tray").start()

    def _snapshot(self) -> dict:
        a = self.app
        return {"state": a.state, "widget_visible": a.widget_visible, "hotkey_error": a.hotkey_error,
                "calls": self._calls_key(), "header": a.menu_status(),
                "icon": a.tray_icon_state(), "tooltip": a.tray_status()}

    def _calls_key(self) -> tuple:
        c = self._calls()
        r = c["review"] or {}
        return r.get("id"), r.get("title"), c["failed"]

    def update(self) -> None:
        if self.icon is None:
            return
        try:
            snap, before = self._snapshot(), self._shown or {}
            if snap["icon"] != before.get("icon"):
                self.icon.icon = self._icon_image(snap["icon"])
            if snap["tooltip"] != before.get("tooltip"):
                self.icon.title = f"muesli: {snap['tooltip']}"[:127]
            if self._force_menu or menu_changed(self._shown, snap):
                self.icon.update_menu()
            self._shown, self._force_menu = snap, False
        except Exception as err:
            self.app.logger.error("tray update failed: %s", err)

    def refresh_menu(self) -> None:
        """A transcript is ready or failed: re-read the sessions now and rebuild."""
        self._last_at = float("-inf")
        self._force_menu = True
        self.update()

    def notify(self, title: str, body: str) -> None:
        try:
            if self.icon is not None:
                self.icon.notify(body, title)
        except Exception as err:
            self.app.logger.error("tray notify failed: %s", err)

    def stop(self) -> None:
        if self.icon is not None:
            self.icon.stop()
