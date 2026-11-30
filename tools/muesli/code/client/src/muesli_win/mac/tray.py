"""The menu bar item: the Windows tray menu, item for item, sent to muesli.app
as a list. The app sends back the id of the item clicked."""
import base64
import io
import subprocess
import time
from pathlib import Path

from ..icons import make_icon
from ..tray import menu_calls

ICON_PX = 36                       # 18 pt menu bar icon at 2x
TEMPLATE_STATES = ("idle", "pending")   # light grey on Windows' dark taskbar; on a Mac, follow the menu bar


def menu_items(app, calls: dict) -> list[dict]:
    """Visible items only, in the Windows order. Each is {id, label, enabled} or {sep: True}."""
    idle = app.state == "idle"
    out = [{"id": "status", "label": app.menu_status(), "enabled": False}, {"sep": True}]
    if idle:
        out.append({"id": "record", "label": "Record", "enabled": True})
    else:
        out += [{"id": "pause", "label": "Resume" if app.state == "paused" else "Pause", "enabled": True},
                {"id": "stop", "label": "Stop and save", "enabled": True},
                {"id": "discard", "label": "Discard recording…", "enabled": True}]
    if not app.widget_visible:
        out.append({"id": "show", "label": "Show window", "enabled": True})
    if calls["review"] is not None:
        out += [{"id": "review", "label": f"Review: {calls['review'].get('title') or 'untitled call'}", "enabled": True},
                {"id": "file", "label": "File as is", "enabled": True}]
    if calls["failed"]:
        out.append({"id": "failed", "label": "Last call: transcription failed", "enabled": False})
    out += [{"sep": True},
            {"id": "reset_pos", "label": "Reset window position", "enabled": True},
            {"id": "settings", "label": "Settings…", "enabled": True},
            {"id": "log", "label": "Open log", "enabled": True},
            {"id": "quit", "label": "Quit", "enabled": True}]
    return out


def icon_png(state: str) -> str:
    buf = io.BytesIO()
    make_icon(state, ICON_PX).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class MacTray:
    def __init__(self, app, ui, uploader, log_path: Path, open_settings, channel, opener=None):
        self.app, self.ui, self.uploader = app, ui, uploader
        self.log_path = Path(log_path)
        self.open_settings = open_settings
        self.ch = channel
        self.opener = opener or (lambda *args: subprocess.Popen(["open", *args]))
        self._last = None
        self._last_at = float("-inf")
        self._sent: dict = {}

    def _calls(self) -> dict:
        if time.monotonic() - self._last_at > 5:
            self._last, self._last_at = menu_calls(self.uploader.sessions()), time.monotonic()
        return self._last

    def start(self) -> None:
        self.update()

    def stop(self) -> None:
        pass

    def update(self) -> None:
        try:
            a = self.app
            state = a.tray_icon_state()
            msg = {"t": "tray", "tooltip": f"muesli: {a.tray_status()}", "menu": menu_items(a, self._calls())}
            if state != self._sent.get("state"):
                msg["icon"], msg["template"] = icon_png(state), state in TEMPLATE_STATES
            if msg["tooltip"] == self._sent.get("tooltip") and msg["menu"] == self._sent.get("menu") and "icon" not in msg:
                return
            self.ch.send(msg)
            self._sent = {"state": state, "tooltip": msg["tooltip"], "menu": msg["menu"]}
        except Exception as err:
            self.app.logger.error("tray update failed: %s", err)

    def refresh_menu(self) -> None:
        self._last_at = float("-inf")
        self.update()

    def notify(self, title: str, body: str) -> None:
        self.ch.send({"t": "notify", "id": None, "title": title, "body": body, "buttons": [], "default": "",
                      "expire_s": None})

    def clicked(self, item: str) -> None:
        """A menu item, on the UI thread."""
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
            r = self._calls()["review"]
            if r and r.get("review_url"):
                a.review(r["review_url"])
        elif item == "file":
            r = self._calls()["review"]
            if r:
                a.file_as_is(r["id"])
        elif item == "reset_pos":
            a.reset_widget_pos()
        elif item == "settings":
            self.open_settings()
        elif item == "log":
            self.opener("-t", str(self.log_path))
        elif item == "quit":
            a.quit()
