"""The tray icon and menu (pystray, detached so tkinter keeps the main thread).
Menu callbacks run on pystray's thread and hand everything to the UI queue."""
import os
import time
from pathlib import Path

from .icons import make_icon
from . import winglue

MENU_KEYS = ("state", "widget_visible", "calls", "hotkey_error", "header")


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

    def _menu(self):
        import pystray
        a = self.app
        has_review = lambda i: self._calls()["review"] is not None
        return pystray.Menu(
            pystray.MenuItem(lambda i: a.menu_status(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Record", self._do(a.start), visible=lambda i: a.state == "idle"),
            pystray.MenuItem(lambda i: "Resume" if a.state == "paused" else "Pause", self._do(a.toggle_pause),
                             visible=lambda i: a.state != "idle"),
            pystray.MenuItem("Stop and save", self._do(a.stop, "user"), visible=lambda i: a.state != "idle"),
            pystray.MenuItem("Discard recording…", self._do(a.discard_from_tray), visible=lambda i: a.state != "idle"),
            # the left-click action (pystray runs the default item even when it is hidden): showing
            # the window never records; Record as the default started calls by mistake
            pystray.MenuItem("Show window", self._do(a.show_widget), visible=lambda i: not a.widget_visible,
                             default=True),
            pystray.MenuItem(lambda i: f"Review: {(self._calls()['review'] or {}).get('title') or 'untitled call'}",
                             self._do(self._review), visible=has_review),
            pystray.MenuItem("File as is", self._do(self._file), visible=has_review),
            pystray.MenuItem("Last call: transcription failed", None, enabled=False,
                             visible=lambda i: self._calls()["failed"]),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reset window position", self._do(a.reset_widget_pos)),
            pystray.MenuItem("Settings…", self._do(self.open_settings)),
            pystray.MenuItem("Open log", self._do(os.startfile, str(self.log_path))),
            pystray.MenuItem("Quit", self._do(a.quit)),
        )

    def start(self) -> None:
        """Run pystray's own loop on a daemon thread; tkinter keeps the main thread."""
        import threading

        import pystray
        self.icon = pystray.Icon("muesli", icon=make_icon("idle", self.px), title="muesli", menu=self._menu())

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
                self.icon.icon = make_icon(snap["icon"], self.px)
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
